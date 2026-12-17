import 'dart:typed_data';

import 'package:cross_file/cross_file.dart';
import 'package:dio/dio.dart';
import 'package:file_selector/file_selector.dart' as fs;
import 'authenticated_download_failure.dart';

class AuthenticatedDownloadPlatform {
  const AuthenticatedDownloadPlatform();

  Future<void> startDownload({
    required Uri uri,
    required Map<String, String> headers,
    String? suggestedName,
    bool Function()? isCurrent,
  }) async {
    if (isCurrent != null && !isCurrent()) return;
    final response = await Dio().get<List<int>>(
      uri.toString(),
      options: Options(
        responseType: ResponseType.bytes,
        headers: headers,
        validateStatus: (_) => true,
      ),
    );
    if (isCurrent != null && !isCurrent()) return;
    final status = response.statusCode ?? 0;
    if (status < 200 || status >= 300) {
      throw AuthenticatedDownloadFailure(status);
    }
    final responseBytes = response.data;
    if (responseBytes == null || responseBytes.isEmpty) {
      throw StateError('Download response was empty.');
    }

    final filename =
        _filenameFromContentDisposition(
          response.headers.value('content-disposition'),
        ) ??
        _safeFilename(suggestedName) ??
        _filenameFromUri(uri);
    final location = await fs.getSaveLocation(suggestedName: filename);
    if (isCurrent != null && !isCurrent()) return;
    if (location == null) {
      throw StateError('Download destination was not selected.');
    }
    final file = XFile.fromData(
      Uint8List.fromList(responseBytes),
      mimeType: response.headers.value('content-type'),
      name: filename,
    );
    await file.saveTo(location.path);
  }
}

String _filenameFromUri(Uri uri) {
  final lastSegment = uri.pathSegments.isEmpty ? null : uri.pathSegments.last;
  return _safeFilename(lastSegment) ?? 'download';
}

String? _filenameFromContentDisposition(String? header) {
  final value = header?.trim();
  if (value == null || value.isEmpty) return null;
  final encoded = RegExp(
    r"filename\*\s*=\s*UTF-8''([^;]+)",
    caseSensitive: false,
  ).firstMatch(value);
  if (encoded != null) {
    return _safeFilename(Uri.decodeFull(encoded.group(1) ?? ''));
  }
  final quoted = RegExp(
    r'filename\s*=\s*"([^"]+)"',
    caseSensitive: false,
  ).firstMatch(value);
  if (quoted != null) {
    return _safeFilename(quoted.group(1));
  }
  final plain = RegExp(
    r'filename\s*=\s*([^;]+)',
    caseSensitive: false,
  ).firstMatch(value);
  return _safeFilename(plain?.group(1));
}

String? _safeFilename(String? value) {
  final normalized = value
      ?.trim()
      .replaceAll(RegExp(r'[\\/:*?"<>|]'), '-')
      .replaceAll(RegExp(r'\s+'), ' ');
  if (normalized == null || normalized.isEmpty) return null;
  return normalized;
}
