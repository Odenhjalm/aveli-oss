import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;

import 'package:http/http.dart' as http;

import 'package:aveli/features/media/data/media_pipeline_repository.dart';

import 'home_player_tus_upload_observability.dart';
import 'wav_upload_source.dart';
import 'wav_upload_types.dart';

const _defaultTusChunkSizeBytes = 6 * 1024 * 1024;
const _tusVersion = '1.0.0';

Future<void> uploadHomePlayerTusSignedFile({
  required MediaUploadTarget upload,
  required WavUploadFile file,
  required String contentType,
  required void Function(int sent, int total) onProgress,
  WavUploadCancelToken? cancelToken,
  http.Client? client,
  HomePlayerTusUploadTelemetrySink? telemetrySink,
}) async {
  final transport = upload.tusTransport;
  if (!upload.hasHomePlayerTusSignedSession || transport == null) {
    throw StateError('home_player_direct_storage_transport_missing');
  }
  final ownsClient = client == null;
  final httpClient = client ?? http.Client();
  final activeTelemetrySink = telemetrySink ?? logHomePlayerTusUploadTelemetry;
  cancelToken?.onCancel(httpClient.close);
  try {
    _throwIfCancelled(cancelToken);
    _throwIfExpired(transport.transportExpiresAt);
    _emitTusTelemetry(
      activeTelemetrySink,
      upload: upload,
      file: file,
      eventName: homePlayerTusUploadStarted,
      result: 'started',
      sentBytes: 0,
      method: 'POST',
    );
    final uploadUrl = await _createTusUpload(
      client: httpClient,
      endpoint: Uri.parse(transport.uploadEndpoint),
      transport: transport,
      totalBytes: file.size,
      cancelToken: cancelToken,
    );
    await _patchTusUpload(
      client: httpClient,
      uploadUrl: uploadUrl,
      transport: transport,
      file: file,
      chunkSize: upload.chunkSize ?? _defaultTusChunkSizeBytes,
      onProgress: onProgress,
      cancelToken: cancelToken,
    );
    _emitTusTelemetry(
      activeTelemetrySink,
      upload: upload,
      file: file,
      eventName: homePlayerTusUploadCompleted,
      result: 'completed',
      sentBytes: file.size,
      method: 'PATCH',
    );
  } on WavUploadFailure catch (error) {
    _emitTusFailureTelemetry(
      activeTelemetrySink,
      upload: upload,
      file: file,
      error: error,
    );
    rethrow;
  } on http.ClientException catch (error) {
    if (cancelToken?.isCancelled == true) {
      _emitTusTelemetry(
        activeTelemetrySink,
        upload: upload,
        file: file,
        eventName: homePlayerTusUploadCancelled,
        result: 'cancelled',
        failureKind: 'cancelled',
      );
      throw const WavUploadFailure(WavUploadFailureKind.cancelled);
    }
    _emitTusTelemetry(
      activeTelemetrySink,
      upload: upload,
      file: file,
      eventName: homePlayerTusUploadFailed,
      result: 'failed',
      failureKind: 'cors_or_network',
      failureStage: 'network',
    );
    throw WavUploadFailure(WavUploadFailureKind.failed, detail: error.message);
  } catch (_) {
    _emitTusTelemetry(
      activeTelemetrySink,
      upload: upload,
      file: file,
      eventName: homePlayerTusUploadFailed,
      result: 'failed',
      failureKind: 'unknown',
    );
    rethrow;
  } finally {
    if (ownsClient) {
      httpClient.close();
    }
  }
}

Future<Uri> _createTusUpload({
  required http.Client client,
  required Uri endpoint,
  required HomePlayerTusUploadTransport transport,
  required int totalBytes,
  WavUploadCancelToken? cancelToken,
}) async {
  final request = http.Request('POST', endpoint);
  request.headers.addAll(_transportHeaders(transport));
  request.headers['Tus-Resumable'] = _tusVersion;
  request.headers['Upload-Length'] = '$totalBytes';
  request.headers['Upload-Metadata'] = _uploadMetadataHeader(
    transport.uploadMetadata,
  );

  final response = await client.send(request);
  _throwIfCancelled(cancelToken);
  if (response.statusCode < 200 || response.statusCode >= 300) {
    throw WavUploadFailure(
      WavUploadFailureKind.failed,
      detail: 'tus_create:${response.statusCode}',
    );
  }
  final location = _responseHeader(response.headers, 'location');
  if (location == null || location.trim().isEmpty) {
    throw const WavUploadFailure(
      WavUploadFailureKind.failed,
      detail: 'tus_create:location_missing',
    );
  }
  return endpoint.resolve(location);
}

Future<void> _patchTusUpload({
  required http.Client client,
  required Uri uploadUrl,
  required HomePlayerTusUploadTransport transport,
  required WavUploadFile file,
  required int chunkSize,
  required void Function(int sent, int total) onProgress,
  WavUploadCancelToken? cancelToken,
}) async {
  final totalBytes = file.size;
  var offset = 0;
  final normalizedChunkSize = math.max(1, chunkSize);
  onProgress(0, totalBytes);
  while (offset < totalBytes) {
    _throwIfCancelled(cancelToken);
    _throwIfExpired(transport.transportExpiresAt);
    final endExclusive = math.min(offset + normalizedChunkSize, totalBytes);
    final chunkBytes = await file.readRangeBytes(offset, endExclusive);
    if (chunkBytes.length != endExclusive - offset) {
      throw const WavUploadFailure(
        WavUploadFailureKind.failed,
        detail: 'tus_patch:short_read',
      );
    }
    final nextOffset = await _patchTusChunk(
      client: client,
      uploadUrl: uploadUrl,
      transport: transport,
      offset: offset,
      chunkBytes: chunkBytes,
      totalBytes: totalBytes,
      cancelToken: cancelToken,
    );
    if (nextOffset <= offset) {
      throw const WavUploadFailure(
        WavUploadFailureKind.failed,
        detail: 'tus_patch:offset_not_advanced',
      );
    }
    offset = nextOffset;
    onProgress(offset.clamp(0, totalBytes), totalBytes);
  }
}

Future<int> _patchTusChunk({
  required http.Client client,
  required Uri uploadUrl,
  required HomePlayerTusUploadTransport transport,
  required int offset,
  required List<int> chunkBytes,
  required int totalBytes,
  WavUploadCancelToken? cancelToken,
}) async {
  for (var attempt = 0; attempt < 2; attempt += 1) {
    final request = http.Request('PATCH', uploadUrl);
    request.headers.addAll(_transportHeaders(transport));
    request.headers['Tus-Resumable'] = _tusVersion;
    request.headers['Upload-Offset'] = '$offset';
    request.headers['Content-Type'] = 'application/offset+octet-stream';
    request.bodyBytes = chunkBytes;
    final response = await client.send(request);
    _throwIfCancelled(cancelToken);
    if (response.statusCode >= 200 && response.statusCode < 300) {
      final header = _responseHeader(response.headers, 'upload-offset');
      return int.tryParse(header ?? '') ?? offset + chunkBytes.length;
    }
    if (attempt == 0 &&
        (response.statusCode == 409 || response.statusCode >= 500)) {
      final resumedOffset = await _fetchTusOffset(
        client: client,
        uploadUrl: uploadUrl,
        transport: transport,
        cancelToken: cancelToken,
      );
      if (resumedOffset >= 0 && resumedOffset <= totalBytes) {
        if (resumedOffset != offset) {
          return resumedOffset;
        }
        continue;
      }
    }
    throw WavUploadFailure(
      WavUploadFailureKind.failed,
      detail: 'tus_patch:${response.statusCode}',
    );
  }
  throw const WavUploadFailure(WavUploadFailureKind.failed);
}

Future<int> _fetchTusOffset({
  required http.Client client,
  required Uri uploadUrl,
  required HomePlayerTusUploadTransport transport,
  WavUploadCancelToken? cancelToken,
}) async {
  final request = http.Request('HEAD', uploadUrl);
  request.headers.addAll(_transportHeaders(transport));
  request.headers['Tus-Resumable'] = _tusVersion;
  final response = await client.send(request);
  _throwIfCancelled(cancelToken);
  if (response.statusCode < 200 || response.statusCode >= 300) {
    return -1;
  }
  return int.tryParse(
        _responseHeader(response.headers, 'upload-offset') ?? '',
      ) ??
      -1;
}

Map<String, String> _transportHeaders(HomePlayerTusUploadTransport transport) {
  final headers = Map<String, String>.from(transport.uploadHeaders);
  headers.removeWhere((key, _) {
    final lower = key.toLowerCase();
    return lower == 'authorization' ||
        lower == 'apikey' ||
        lower == 'x-api-key' ||
        lower == 'tus-resumable';
  });
  return headers;
}

String _uploadMetadataHeader(Map<String, String> metadata) {
  final safeMetadata = _requiredUploadMetadata(metadata);
  final parts = safeMetadata.entries.toList()
    ..sort((left, right) => left.key.compareTo(right.key));
  return parts
      .map((entry) => '${entry.key} ${base64.encode(utf8.encode(entry.value))}')
      .join(',');
}

Map<String, String> _requiredUploadMetadata(Map<String, String> metadata) {
  final safeMetadata = Map<String, String>.from(metadata);
  for (final key in const ['bucketName', 'objectName', 'contentType']) {
    final value = safeMetadata[key];
    if (value == null || value.trim().isEmpty) {
      throw StateError('home_player_direct_storage_metadata_missing:$key');
    }
  }
  return safeMetadata;
}

String? _responseHeader(Map<String, String> headers, String name) {
  final lower = name.toLowerCase();
  for (final entry in headers.entries) {
    if (entry.key.toLowerCase() == lower) {
      return entry.value;
    }
  }
  return null;
}

void _emitTusFailureTelemetry(
  HomePlayerTusUploadTelemetrySink? telemetrySink, {
  required MediaUploadTarget upload,
  required WavUploadFile file,
  required WavUploadFailure error,
}) {
  switch (error.kind) {
    case WavUploadFailureKind.cancelled:
      _emitTusTelemetry(
        telemetrySink,
        upload: upload,
        file: file,
        eventName: homePlayerTusUploadCancelled,
        result: 'cancelled',
        failureKind: 'cancelled',
      );
      break;
    case WavUploadFailureKind.expired:
      _emitTusTelemetry(
        telemetrySink,
        upload: upload,
        file: file,
        eventName: homePlayerTusTransportExpired,
        result: 'rejected',
        failureKind: 'expired_transport',
      );
      break;
    case WavUploadFailureKind.failed:
      _emitTusTelemetry(
        telemetrySink,
        upload: upload,
        file: file,
        eventName: homePlayerTusUploadFailed,
        result: 'failed',
        failureKind: 'transport_failed',
        failureStage: _failureStage(error.detail),
        statusCode: _failureStatusCode(error.detail),
      );
      break;
  }
}

void _emitTusTelemetry(
  HomePlayerTusUploadTelemetrySink? telemetrySink, {
  required MediaUploadTarget upload,
  required WavUploadFile file,
  required String eventName,
  required String result,
  int? sentBytes,
  String? failureKind,
  String? failureStage,
  int? statusCode,
  String? method,
}) {
  if (telemetrySink == null) return;
  final transport = upload.tusTransport;
  telemetrySink(
    HomePlayerTusUploadTelemetry(
      eventName: eventName,
      plane: homePlayerUploadPlaneTransport,
      result: result,
      mediaAssetId: upload.mediaId,
      uploadSessionId: upload.uploadSessionId,
      uploadProtocol: upload.uploadProtocol,
      totalBytes: file.size,
      sentBytes: sentBytes,
      failureKind: failureKind,
      failureStage: failureStage,
      statusCode: statusCode,
      method: method,
      transportHost: _transportHost(transport?.uploadEndpoint),
      metadataKeyCount: transport?.uploadMetadata.length ?? 0,
    ),
  );
}

String? _transportHost(String? endpoint) {
  if (endpoint == null || endpoint.trim().isEmpty) return null;
  final parsed = Uri.tryParse(endpoint.trim());
  if (parsed == null || parsed.host.isEmpty) return null;
  return parsed.host;
}

String? _failureStage(String? detail) {
  final normalized = detail?.trim();
  if (normalized == null || normalized.isEmpty) return null;
  final separator = normalized.indexOf(':');
  if (separator <= 0) return null;
  return normalized.substring(0, separator);
}

int? _failureStatusCode(String? detail) {
  final normalized = detail?.trim();
  if (normalized == null || normalized.isEmpty) return null;
  final separator = normalized.indexOf(':');
  if (separator <= 0 || separator == normalized.length - 1) return null;
  return int.tryParse(normalized.substring(separator + 1));
}

void _throwIfCancelled(WavUploadCancelToken? cancelToken) {
  if (cancelToken?.isCancelled == true) {
    throw const WavUploadFailure(WavUploadFailureKind.cancelled);
  }
}

void _throwIfExpired(DateTime expiresAt) {
  if (expiresAt.toUtc().isBefore(DateTime.now().toUtc())) {
    throw const WavUploadFailure(WavUploadFailureKind.expired);
  }
}
