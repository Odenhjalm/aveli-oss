import 'dart:convert';
import 'dart:typed_data';

import 'package:file_selector/file_selector.dart' as fs;
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'package:aveli/features/media/data/media_pipeline_repository.dart';
import 'package:aveli/features/studio/widgets/home_player_tus_upload.dart';
import 'package:aveli/features/studio/widgets/home_player_tus_upload_observability.dart';
import 'package:aveli/features/studio/widgets/wav_upload_source.dart';
import 'package:aveli/features/studio/widgets/wav_upload_types.dart';

void main() {
  test('Supabase TUS upload sends backend-issued metadata verbatim', () async {
    final requests = <String>[];
    final file = _file(Uint8List.fromList(<int>[1, 2, 3, 4, 5]));
    final client = MockClient((request) async {
      requests.add('${request.method} ${request.url}');
      if (request.method == 'POST') {
        expect(request.headers['Tus-Resumable'], '1.0.0');
        expect(request.headers['Upload-Length'], '5');
        expect(request.headers['x-signature'], 'signed-upload-token');
        expect(
          _decodeTusMetadata(request.headers['Upload-Metadata'] ?? ''),
          <String, String>{
            'bucketName': 'backend-owned-bucket',
            'cacheControl': '3600',
            'contentType': 'audio/backend-authority',
            'objectName': 'backend/owned/source.mp3',
          },
        );
        return http.Response(
          '',
          201,
          headers: {'location': '/storage/v1/upload/resumable/sign/session-1'},
        );
      }
      if (request.method == 'PATCH') {
        expect(request.url.path, '/storage/v1/upload/resumable/sign/session-1');
        expect(request.headers['Tus-Resumable'], '1.0.0');
        expect(request.headers['Upload-Offset'], '0');
        expect(request.bodyBytes, <int>[1, 2, 3, 4, 5]);
        return http.Response('', 204, headers: {'upload-offset': '5'});
      }
      fail('unexpected request ${request.method}');
    });

    final progress = <int>[];
    await uploadHomePlayerTusSignedFile(
      upload: _target(
        chunkSize: 8,
        uploadMetadata: const <String, String>{
          'bucketName': 'backend-owned-bucket',
          'objectName': 'backend/owned/source.mp3',
          'contentType': 'audio/backend-authority',
          'cacheControl': '3600',
        },
      ),
      file: file,
      contentType: 'audio/frontend-local',
      client: client,
      onProgress: (sent, total) => progress.add(sent),
    );

    expect(requests, <String>[
      'POST https://project-ref.local.example.invalid/storage/v1/upload/resumable/sign',
      'PATCH https://project-ref.local.example.invalid/storage/v1/upload/resumable/sign/session-1',
    ]);
    expect(progress, <int>[0, 5]);
  });

  test('local MIME input cannot override backend-issued contentType', () async {
    final metadata = await _captureCreatedMetadata(
      contentType: 'audio/frontend-local',
      uploadMetadata: const <String, String>{
        'bucketName': 'course-media',
        'objectName': 'media/media-1/source',
        'contentType': 'audio/backend-authority',
      },
    );

    expect(metadata['contentType'], 'audio/backend-authority');
  });

  test(
    'frontend cannot alter backend-issued bucketName or objectName',
    () async {
      final metadata = await _captureCreatedMetadata(
        uploadMetadata: const <String, String>{
          'bucketName': 'backend-owned-bucket',
          'objectName': 'backend/owned/source.mp3',
          'contentType': 'audio/mpeg',
        },
      );

      expect(metadata['bucketName'], 'backend-owned-bucket');
      expect(metadata['objectName'], 'backend/owned/source.mp3');
    },
  );

  test('Supabase TUS upload resumes from backend-reported offset', () async {
    final requests = <String>[];
    final file = _file(Uint8List.fromList(<int>[1, 2, 3, 4, 5]));
    final client = MockClient((request) async {
      requests.add(
        '${request.method}:${request.headers['Upload-Offset'] ?? ''}',
      );
      if (request.method == 'POST') {
        return http.Response(
          '',
          201,
          headers: {'location': '/storage/v1/upload/resumable/sign/session-1'},
        );
      }
      if (request.method == 'PATCH' &&
          request.headers['Upload-Offset'] == '0') {
        return http.Response('', 500);
      }
      if (request.method == 'HEAD') {
        return http.Response('', 204, headers: {'upload-offset': '2'});
      }
      if (request.method == 'PATCH' &&
          request.headers['Upload-Offset'] == '2') {
        expect(request.bodyBytes, <int>[3, 4, 5]);
        return http.Response('', 204, headers: {'upload-offset': '5'});
      }
      fail('unexpected request ${request.method}');
    });

    final progress = <int>[];
    await uploadHomePlayerTusSignedFile(
      upload: _target(chunkSize: 8),
      file: file,
      contentType: 'audio/mpeg',
      client: client,
      onProgress: (sent, total) => progress.add(sent),
    );

    expect(requests, <String>['POST:', 'PATCH:0', 'HEAD:', 'PATCH:2']);
    expect(progress, <int>[0, 2, 5]);
  });

  test(
    'expired direct-storage transport fails before network execution',
    () async {
      var networkCalls = 0;
      final telemetry = <HomePlayerTusUploadTelemetry>[];
      final client = MockClient((request) async {
        networkCalls += 1;
        return http.Response('', 500);
      });

      await expectLater(
        uploadHomePlayerTusSignedFile(
          upload: _target(expiresAt: DateTime.utc(2000)),
          file: _file(Uint8List.fromList(<int>[1, 2, 3])),
          contentType: 'audio/mpeg',
          client: client,
          onProgress: (_, _) {},
          telemetrySink: telemetry.add,
        ),
        throwsA(
          isA<WavUploadFailure>().having(
            (error) => error.kind,
            'kind',
            WavUploadFailureKind.expired,
          ),
        ),
      );
      expect(networkCalls, 0);
      expect(telemetry.map((event) => event.eventName), <String>[
        homePlayerTusTransportExpired,
      ]);
      expect(telemetry.single.failureKind, 'expired_transport');
    },
  );

  test(
    'TUS telemetry separates started and completed transport events',
    () async {
      final telemetry = <HomePlayerTusUploadTelemetry>[];
      final client = MockClient((request) async {
        if (request.method == 'POST') {
          return http.Response(
            '',
            201,
            headers: {
              'location': '/storage/v1/upload/resumable/sign/session-1',
            },
          );
        }
        if (request.method == 'PATCH') {
          return http.Response('', 204, headers: {'upload-offset': '3'});
        }
        fail('unexpected request ${request.method}');
      });

      await uploadHomePlayerTusSignedFile(
        upload: _target(chunkSize: 8),
        file: _file(Uint8List.fromList(<int>[1, 2, 3])),
        contentType: 'audio/mpeg',
        client: client,
        onProgress: (_, _) {},
        telemetrySink: telemetry.add,
      );

      expect(telemetry.map((event) => event.eventName), <String>[
        homePlayerTusUploadStarted,
        homePlayerTusUploadCompleted,
      ]);
      expect(telemetry.map((event) => event.plane).toSet(), <String>{
        homePlayerUploadPlaneTransport,
      });
      expect(telemetry.last.sentBytes, 3);
      final serialized = telemetry
          .map((event) => event.toSafeFields().toString())
          .join('\n');
      expect(serialized, isNot(contains('signed-upload-token')));
      expect(serialized, isNot(contains('media/media-1/source')));
      expect(serialized, isNot(contains('/storage/v1/upload/resumable/sign')));
      expect(serialized, isNot(contains('media_asset_upload')));
      expect(serialized, isNot(contains('processing_readiness')));
    },
  );

  test('TUS failed telemetry is distinguishable from completed', () async {
    final telemetry = <HomePlayerTusUploadTelemetry>[];
    final client = MockClient((request) async {
      if (request.method == 'POST') {
        return http.Response('', 500);
      }
      fail('unexpected request ${request.method}');
    });

    await expectLater(
      uploadHomePlayerTusSignedFile(
        upload: _target(chunkSize: 8),
        file: _file(Uint8List.fromList(<int>[1, 2, 3])),
        contentType: 'audio/mpeg',
        client: client,
        onProgress: (_, _) {},
        telemetrySink: telemetry.add,
      ),
      throwsA(isA<WavUploadFailure>()),
    );

    expect(telemetry.map((event) => event.eventName), <String>[
      homePlayerTusUploadStarted,
      homePlayerTusUploadFailed,
    ]);
    expect(telemetry.last.failureKind, 'transport_failed');
    expect(telemetry.last.failureStage, 'tus_create');
    expect(telemetry.last.statusCode, 500);
  });

  test('TUS cancellation telemetry is not reported as completion', () async {
    final telemetry = <HomePlayerTusUploadTelemetry>[];
    final cancelToken = WavUploadCancelToken()..cancel();
    var networkCalls = 0;
    final client = MockClient((request) async {
      networkCalls += 1;
      return http.Response('', 500);
    });

    await expectLater(
      uploadHomePlayerTusSignedFile(
        upload: _target(chunkSize: 8),
        file: _file(Uint8List.fromList(<int>[1, 2, 3])),
        contentType: 'audio/mpeg',
        client: client,
        onProgress: (_, _) {},
        cancelToken: cancelToken,
        telemetrySink: telemetry.add,
      ),
      throwsA(isA<WavUploadFailure>()),
    );

    expect(networkCalls, 0);
    expect(telemetry.map((event) => event.eventName), <String>[
      homePlayerTusUploadCancelled,
    ]);
    expect(telemetry.single.failureKind, 'cancelled');
  });

  test(
    'TUS network failures are classified without leaking transport secrets',
    () async {
      final telemetry = <HomePlayerTusUploadTelemetry>[];
      final client = MockClient((request) async {
        throw http.ClientException(
          'Failed to fetch signed upload URL x-signature=signed-upload-token',
          request.url,
        );
      });

      await expectLater(
        uploadHomePlayerTusSignedFile(
          upload: _target(chunkSize: 8),
          file: _file(Uint8List.fromList(<int>[1, 2, 3])),
          contentType: 'audio/mpeg',
          client: client,
          onProgress: (_, _) {},
          telemetrySink: telemetry.add,
        ),
        throwsA(isA<WavUploadFailure>()),
      );

      expect(telemetry.last.eventName, homePlayerTusUploadFailed);
      expect(telemetry.last.failureKind, 'cors_or_network');
      final serialized = telemetry
          .map((event) => event.toSafeFields().toString())
          .join('\n');
      expect(serialized, isNot(contains('signed-upload-token')));
      expect(serialized, isNot(contains('x-signature')));
      expect(serialized, isNot(contains('signed upload URL')));
    },
  );

  test('missing backend-issued TUS metadata fails closed', () async {
    for (final missingKey in const [
      'bucketName',
      'objectName',
      'contentType',
    ]) {
      var networkCalls = 0;
      final client = MockClient((request) async {
        networkCalls += 1;
        return http.Response('', 500);
      });
      final metadata = <String, String>{
        'bucketName': 'course-media',
        'objectName': 'media/media-1/source',
        'contentType': 'audio/mpeg',
      }..remove(missingKey);

      await expectLater(
        uploadHomePlayerTusSignedFile(
          upload: _target(uploadMetadata: metadata),
          file: _file(Uint8List.fromList(<int>[1, 2, 3])),
          contentType: 'audio/mpeg',
          client: client,
          onProgress: (_, _) {},
        ),
        throwsA(
          isA<StateError>().having(
            (error) => error.message,
            'message',
            'home_player_direct_storage_metadata_missing:$missingKey',
          ),
        ),
      );
      expect(networkCalls, 0);
    }
  });

  test('blank backend-issued TUS metadata fails closed', () async {
    for (final blankKey in const ['bucketName', 'objectName', 'contentType']) {
      var networkCalls = 0;
      final client = MockClient((request) async {
        networkCalls += 1;
        return http.Response('', 500);
      });
      final metadata = <String, String>{
        'bucketName': 'course-media',
        'objectName': 'media/media-1/source',
        'contentType': 'audio/mpeg',
      };
      metadata[blankKey] = '   ';

      await expectLater(
        uploadHomePlayerTusSignedFile(
          upload: _target(uploadMetadata: metadata),
          file: _file(Uint8List.fromList(<int>[1, 2, 3])),
          contentType: 'audio/mpeg',
          client: client,
          onProgress: (_, _) {},
        ),
        throwsA(isA<StateError>()),
      );
      expect(networkCalls, 0);
    }
  });

  test('response parser accepts backend signed Supabase TUS endpoint', () {
    final target = MediaUploadTarget.fromCanonicalMediaAssetResponse(
      _canonicalTusUploadPayload(
        uploadEndpoint:
            'https://project-ref.local.example.invalid/storage/v1/upload/resumable/sign',
      ),
    );

    expect(target.uploadProtocol, 'supabase_tus_signed');
    expect(
      target.tusTransport?.uploadEndpoint,
      'https://project-ref.local.example.invalid/storage/v1/upload/resumable/sign',
    );
    expect(target.tusTransport?.uploadMetadata['bucketName'], 'course-media');
    expect(
      target.tusTransport?.uploadMetadata['objectName'],
      'media/media-1/source',
    );
  });

  test('response parser rejects unsafe non-signed TUS endpoints', () {
    for (final endpoint in const [
      'https://project-ref.local.example.invalid/storage/v1/upload/resumable',
      'https://project-ref.local.example.invalid/storage/v1/object/sign/path',
      'https://example.com/storage/v1/upload/resumable/sign',
      'http://project-ref.local.example.invalid/storage/v1/upload/resumable/sign',
      'https://project-ref.local.example.invalid/storage/v1/upload/resumable/sign?token=raw',
    ]) {
      expect(
        () => MediaUploadTarget.fromCanonicalMediaAssetResponse(
          _canonicalTusUploadPayload(uploadEndpoint: endpoint),
        ),
        throwsA(isA<StateError>()),
      );
    }
  });
}

WavUploadFile _file(Uint8List bytes) {
  return WavUploadFile(
    fs.XFile.fromData(bytes, name: 'demo.mp3', mimeType: 'audio/mpeg'),
    'audio/mpeg',
    bytes.length,
  );
}

MediaUploadTarget _target({
  int chunkSize = 6 * 1024 * 1024,
  DateTime? expiresAt,
  Map<String, String> uploadMetadata = const <String, String>{
    'bucketName': 'course-media',
    'objectName': 'media/media-1/source',
    'contentType': 'audio/mpeg',
  },
}) {
  final resolvedExpiry =
      expiresAt ?? DateTime.now().toUtc().add(const Duration(hours: 1));
  return MediaUploadTarget(
    mediaId: 'media-1',
    uploadSessionId: 'upload-session-1',
    uploadEndpoint:
        'https://project-ref.local.example.invalid/storage/v1/upload/resumable/sign',
    expiresAt: resolvedExpiry,
    uploadProtocol: 'supabase_tus_signed',
    finalizeEndpoint:
        '/api/media-assets/media-1/upload-sessions/upload-session-1/finalize',
    chunkSize: chunkSize,
    tusTransport: HomePlayerTusUploadTransport(
      transportProtocol: 'supabase_tus_signed',
      uploadEndpoint:
          'https://project-ref.local.example.invalid/storage/v1/upload/resumable/sign',
      uploadMethod: 'POST',
      uploadHeaders: const <String, String>{
        'tus-resumable': '1.0.0',
        'x-signature': 'signed-upload-token',
        'x-upsert': 'false',
      },
      uploadMetadata: uploadMetadata,
      transportExpiresAt: resolvedExpiry,
    ),
  );
}

Map<String, Object?> _canonicalTusUploadPayload({
  required String uploadEndpoint,
}) {
  return <String, Object?>{
    'media_asset_id': 'media-1',
    'asset_state': 'pending_upload',
    'upload_session_id': 'upload-session-1',
    'upload_protocol': 'supabase_tus_signed',
    'transport': <String, Object?>{
      'transport_protocol': 'supabase_tus_signed',
      'upload_endpoint': uploadEndpoint,
      'upload_method': 'POST',
      'upload_headers': <String, Object?>{
        'tus-resumable': '1.0.0',
        'x-signature': 'signed-upload-token',
        'x-upsert': 'false',
      },
      'upload_metadata': <String, Object?>{
        'bucketName': 'course-media',
        'objectName': 'media/media-1/source',
        'contentType': 'audio/mpeg',
        'cacheControl': '3600',
      },
      'transport_expires_at': '2027-04-21T12:00:00Z',
    },
    'session_status_endpoint':
        '/api/media-assets/media-1/upload-sessions/upload-session-1/status',
    'finalize_endpoint':
        '/api/media-assets/media-1/upload-sessions/upload-session-1/finalize',
    'expires_at': '2027-04-21T12:00:00Z',
  };
}

Future<Map<String, String>> _captureCreatedMetadata({
  String contentType = 'audio/mpeg',
  required Map<String, String> uploadMetadata,
}) async {
  String? createdMetadata;
  final client = MockClient((request) async {
    if (request.method == 'POST') {
      createdMetadata = request.headers['Upload-Metadata'];
      return http.Response(
        '',
        201,
        headers: {'location': '/storage/v1/upload/resumable/sign/session-1'},
      );
    }
    if (request.method == 'PATCH') {
      return http.Response('', 204, headers: {'upload-offset': '3'});
    }
    fail('unexpected request ${request.method}');
  });

  await uploadHomePlayerTusSignedFile(
    upload: _target(chunkSize: 8, uploadMetadata: uploadMetadata),
    file: _file(Uint8List.fromList(<int>[1, 2, 3])),
    contentType: contentType,
    client: client,
    onProgress: (_, _) {},
  );

  return _decodeTusMetadata(createdMetadata ?? '');
}

Map<String, String> _decodeTusMetadata(String header) {
  final decoded = <String, String>{};
  for (final part in header.split(',')) {
    final trimmed = part.trim();
    if (trimmed.isEmpty) {
      continue;
    }
    final separator = trimmed.indexOf(' ');
    if (separator <= 0) {
      throw StateError('invalid test metadata part');
    }
    final key = trimmed.substring(0, separator);
    final encodedValue = trimmed.substring(separator + 1);
    decoded[key] = String.fromCharCodes(base64.decode(encodedValue));
  }
  return decoded;
}
