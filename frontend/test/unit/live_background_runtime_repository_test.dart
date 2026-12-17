import 'dart:async';
import 'dart:convert';
import 'package:crypto/crypto.dart';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/features/classrooms/data/live_background_runtime_repository.dart';
import 'package:aveli/features/classrooms/application/live_background_raw_camera_fallback.dart';
import 'package:aveli/shared/media/capture/local_media_session.dart';
import 'package:aveli/shared/media/processing/video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

void main() {
  test(
    'room warning state requires surviving raw track after effect failure',
    () {
      final raw = Object();
      final rawTrack = LocalVideoTrackSlot<Object, Object>(
        id: 'camera',
        deviceId: 'device',
        rawTrack: raw,
        processedTrack: raw,
        processingMode: VirtualBackgroundMode.none,
        preservesRawTrackIdentity: true,
      );
      LocalMediaSessionState<Object, Object> media({
        bool cameraEnabled = true,
        LocalVideoTrackSlot<Object, Object>? track,
      }) => LocalMediaSessionState<Object, Object>(
        phase: LocalMediaSessionPhase.ready,
        cameras: const [],
        microphones: const [],
        cameraEnabled: cameraEnabled,
        microphoneEnabled: true,
        microphoneMuted: false,
        cameraTrack: track,
      );
      const failed = VideoProcessingModeState(
        phase: VideoProcessingModePhase.failed,
        activeMode: VirtualBackgroundMode.none,
        requestedMode: VirtualBackgroundMode.image,
      );
      expect(isRawCameraFallback(failed, media(track: rawTrack)), isTrue);
      expect(
        isRawCameraFallback(
          failed,
          media(cameraEnabled: false, track: rawTrack),
        ),
        isFalse,
      );
      expect(isRawCameraFallback(failed, media()), isFalse);
      expect(
        isRawCameraFallback(
          failed,
          media(
            track: LocalVideoTrackSlot<Object, Object>(
              id: 'camera',
              deviceId: 'device',
              rawTrack: raw,
              processedTrack: Object(),
              processingMode: VirtualBackgroundMode.none,
              preservesRawTrackIdentity: true,
            ),
          ),
        ),
        isFalse,
      );
      expect(
        isRawCameraFallback(
          failed,
          media(
            track: LocalVideoTrackSlot<Object, Object>(
              id: 'camera',
              deviceId: 'device',
              rawTrack: raw,
              processedTrack: Object(),
              processingMode: VirtualBackgroundMode.image,
              preservesRawTrackIdentity: false,
            ),
          ),
        ),
        isFalse,
      );
      expect(
        isRawCameraFallback(
          const VideoProcessingModeState(
            phase: VideoProcessingModePhase.failed,
            activeMode: VirtualBackgroundMode.none,
            requestedMode: VirtualBackgroundMode.none,
          ),
          media(track: rawTrack),
        ),
        isFalse,
      );
    },
  );

  test('fallback warning parser accepts only a hash-bound Swedish bundle', () {
    final body = liveBackgroundFallbackWarningTestPayload();
    final valid = LiveBackgroundFallbackWarningSurface.fromJson(body);
    expect(
      valid.rawCameraRoomVisible,
      'Bakgrundseffekten fungerar inte. Kameran fortsätter utan effekt. Ditt rum kan nu synas för deltagarna.',
    );
    for (final changed in <Map<String, dynamic>>[
      {...body, 'surface_id': 'media_system.live_background.controls.v1'},
      {...body, 'actions': <Object>[]},
      {...body, 'text_bundles': <Object>[]},
      {
        ...body,
        'text_bundles': [
          {
            ...((body['text_bundles'] as List).single as Map),
            'hash': 'sha256:${List.filled(64, '0').join()}',
          },
        ],
      },
    ]) {
      expect(
        () => LiveBackgroundFallbackWarningSurface.fromJson(changed),
        throwsFormatException,
      );
    }
  });

  for (final status in [401, 403, 404]) {
    test(
      'optional warning HTTP$status cannot change auth or v1 controls',
      () async {
        final tokens = _Tokens();
        final observer = AuthHttpObserver();
        final events = <AuthHttpEvent>[];
        final sub = observer.events.listen(events.add);
        final client = ApiClient(
          baseUrl: 'https://api.test',
          tokenStorage: tokens,
          authObserver: observer,
        );
        var requests = 0;
        client.raw.httpClientAdapter = _Adapter((options) async {
          requests++;
          expect(options.headers['Authorization'], 'Bearer access');
          if (options.path == LiveBackgroundRuntimeRepository.surfacePath) {
            return ResponseBody.fromString(
              jsonEncode(liveBackgroundBackendV1Payload()),
              200,
              headers: {
                Headers.contentTypeHeader: ['application/json'],
              },
            );
          }
          expect(
            options.path,
            LiveBackgroundRuntimeRepository.fallbackWarningSurfacePath,
          );
          return ResponseBody.fromString(
            '{}',
            status,
            headers: {
              Headers.contentTypeHeader: ['application/json'],
            },
          );
        });
        final repository = LiveBackgroundRuntimeRepository(client);
        await expectLater(
          repository.fetchFallbackWarningSurface(),
          throwsA(anything),
        );
        expect(
          (await repository.fetchSurface()).text('status.camera_fallback'),
          'Kameran fortsätter utan bakgrundseffekt.',
        );
        await Future<void>.delayed(Duration.zero);
        expect(requests, 2);
        expect(tokens.refreshReads, 0);
        expect(events, isEmpty);
        repository.dispose();
        await sub.cancel();
        observer.dispose();
      },
    );
  }

  test(
    'v2 preserves first failure across cleanup/fallback and retry has a new ID',
    () async {
      final h = _V2Harness();
      await h.repository.fetchPreflightSurface();
      final attempt = h.repository.beginAttempt(mode: 'image', stage: 'effect');
      expect(attempt.usesV2, isTrue);
      attempt.record(
        'failed',
        stage: 'processor',
        failure: LiveBackgroundFailure.processorInit,
      );
      final first = Map<String, Object?>.of(attempt.firstFailure!);
      expect(
        () => attempt.firstFailure!['stage'] = 'other',
        throwsUnsupportedError,
      );
      attempt.record(
        'failed',
        stage: 'cleanup',
        failure: LiveBackgroundFailure.cleanupFailed,
      );
      attempt.finish('succeeded', stage: 'fallback', mode: 'none');
      attempt.record(
        'failed',
        stage: 'output',
        failure: LiveBackgroundFailure.frameStalled,
      );
      await _drainDiagnostics();
      expect(h.posts, hasLength(4));
      expect(
        h.posts.every(
          (r) => r.path == LiveBackgroundRuntimeRepository.diagnosticsV2Path,
        ),
        isTrue,
      );
      final events = h.posts
          .map((r) => Map<String, dynamic>.from(r.data as Map))
          .toList();
      expect(events.map((e) => e['sequence']), [1, 2, 3, 4]);
      expect(events.first.containsKey('first_failure'), isFalse);
      for (final event in events.skip(1)) {
        expect(event['first_failure'], first);
        expect(event['schema_version'], 'live_background_diagnostics_v2');
        expect(event['runtime'], h.metadata.toJson());
      }
      expect(events.last['mode'], 'none');
      final retry = h.repository.beginAttempt(
        mode: 'image',
        stage: 'effect',
        retry: true,
      );
      expect(retry.id, isNot(attempt.id));
      expect(retry.firstFailure, isNull);
      retry.finish('superseded');
      await _drainDiagnostics();
      expect(h.posts.skip(4).map((r) => (r.data as Map)['event']), [
        'retry',
        'started',
        'superseded',
      ]);
      h.repository.dispose();
    },
  );

  test(
    'in-flight v1 stays v1 after negotiation and v2-only observations never fabricate v1 events',
    () async {
      final h = _V2Harness();
      final old = h.repository.beginAttempt(mode: 'image', stage: 'effect');
      expect(old.usesV2, isFalse);
      await h.repository.fetchPreflightSurface();
      old.record('succeeded', stage: 'output');
      old.record(
        'failed',
        stage: 'processor',
        failure: LiveBackgroundFailure.processorTransform,
      );
      old.finish('failed', failure: LiveBackgroundFailure.processorInit);
      await _drainDiagnostics();
      expect(h.posts, hasLength(2));
      expect(
        h.posts.every(
          (r) => r.path == LiveBackgroundRuntimeRepository.diagnosticsPath,
        ),
        isTrue,
      );
      expect(
        h.posts.any((r) => (r.data as Map).containsKey('schema_version')),
        isFalse,
      );
      final next = h.repository.beginAttempt(mode: 'image', stage: 'effect');
      expect(next.usesV2, isTrue);
      next.finish('superseded');
      await _drainDiagnostics();
      h.repository.dispose();
    },
  );

  test('old backend and malformed extension keep diagnostics v1', () async {
    for (final status in [404, 200]) {
      final h = _V2Harness(surfaceStatus: status, surfacePayload: {});
      await expectLater(
        h.repository.fetchPreflightSurface(),
        throwsA(anything),
      );
      final attempt = h.repository.beginAttempt(mode: 'image', stage: 'effect');
      expect(attempt.usesV2, isFalse);
      attempt.finish('succeeded');
      await _drainDiagnostics();
      expect(
        h.posts.every(
          (r) => r.path == LiveBackgroundRuntimeRepository.diagnosticsPath,
        ),
        isTrue,
      );
      h.repository.dispose();
    }
  });

  for (final status in [401, 403, 404, 422, 429, 500]) {
    test(
      'v2 HTTP$status does not recover/logout/retry or downgrade to v1',
      () async {
        final h = _V2Harness(diagnosticStatus: status);
        await h.repository.fetchPreflightSurface();
        final attempt = h.repository.beginAttempt(
          mode: 'image',
          stage: 'effect',
        );
        attempt.finish('failed', failure: LiveBackgroundFailure.processorInit);
        await _drainDiagnostics();
        expect(h.posts, hasLength(2));
        expect(
          h.posts.every(
            (r) => r.path == LiveBackgroundRuntimeRepository.diagnosticsV2Path,
          ),
          isTrue,
        );
        expect(h.tokens.refreshReads, 0);
        h.repository.dispose();
      },
    );
  }

  testWidgets(
    'v2 transport keeps total five-second deadline and cancellation',
    (tester) async {
      final tokens = _Tokens();
      final client = ApiClient(
        baseUrl: 'https://api.test',
        tokenStorage: tokens,
      );
      final held = Completer<ResponseBody>();
      final adapter = _CancellableAdapter(held);
      client.raw.httpClientAdapter = adapter;
      final repository = LiveBackgroundRuntimeRepository(client);
      final pending = repository.sendDiagnosticV2({'controlled': true});
      await tester.pump();
      await tester.pump(const Duration(seconds: 5));
      await pending;
      expect(adapter.calls, 1);
      expect(adapter.cancelled, isTrue);
      held.complete(ResponseBody.fromString('', 204));
      await tester.pump();
      repository.dispose();
    },
  );

  test('v2 held token cannot dispatch after scope loss', () async {
    final tokens = _HeldTokens();
    var current = true;
    var requests = 0;
    final client = ApiClient(baseUrl: 'https://api.test', tokenStorage: tokens);
    client.raw.httpClientAdapter = _Adapter((options) async {
      requests++;
      return ResponseBody.fromString('', 204);
    });
    final repo = LiveBackgroundRuntimeRepository(
      client,
      isCurrent: () => current,
    );
    final pending = repo.sendDiagnosticV2({'controlled': true});
    await tokens.entered.future;
    current = false;
    tokens.token.complete('new-scope-token');
    await pending;
    expect(requests, 0);
    repo.dispose();
  });

  test(
    'runtime metadata is coarse, bounded and never retains raw UA or inferred Windows version',
    () {
      const build = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';
      for (final row in [
        (
          'Mozilla/5.0 (Windows NT 10.0) Chrome/141.0.0.0 Safari/537.36 Edg/141.0.0.0 private-secret',
          'edge',
          141,
          'windows',
        ),
        (
          'Mozilla/5.0 (Windows NT 10.0) Chrome/140.0.0.0 Safari/537.36',
          'chrome',
          140,
          'windows',
        ),
        (
          'Mozilla/5.0 (X11; Linux x86_64) Firefox/142.0',
          'firefox',
          142,
          'linux',
        ),
        (
          'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Version/18.0 Safari/605.1.15',
          'safari',
          18,
          'macos',
        ),
        (
          'Mozilla/5.0 (Linux; Android 14) Chrome/141.0.0.0',
          'chrome',
          141,
          'android',
        ),
        (
          'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0) Version/18.0 Mobile/15E Safari/604.1',
          'safari',
          18,
          'ios',
        ),
      ]) {
        final runtime = LiveBackgroundRuntimeMetadata.fromUserAgent(
          row.$1,
          buildCommit: build,
          buildNumber: '123',
        ).toJson();
        expect(runtime, {
          'build_commit': build,
          'build_number': '123',
          'browser_family': row.$2,
          'browser_major': row.$3,
          'os_family': row.$4,
          'os_major': null,
        });
        expect(jsonEncode(runtime), isNot(contains('private-secret')));
      }
      final unknown = LiveBackgroundRuntimeMetadata.fromUserAgent(
        null,
        buildCommit: 'private',
        buildNumber: 'secret',
      ).toJson();
      expect(unknown, {
        'build_commit': null,
        'build_number': null,
        'browser_family': 'unknown',
        'browser_major': null,
        'os_family': 'unknown',
        'os_major': null,
      });
      expect(
        LiveBackgroundRuntimeMetadata.fromUserAgent(
          'Chrome/1000',
        ).toJson()['browser_major'],
        isNull,
      );
      expect(
        LiveBackgroundRuntimeMetadata.fromUserAgent(
          'x' * 4097,
        ).toJson()['browser_family'],
        'unknown',
      );
    },
  );

  test(
    'closed client schema drops unknown fields and caps an attempt at100 events',
    () async {
      final h = _V2Harness();
      await h.repository.fetchPreflightSurface();
      final attempt = h.repository.beginAttempt(mode: 'image', stage: 'effect');
      attempt.record('started', stage: 'private-url');
      attempt.record('private-error', stage: 'output');
      attempt.record('failed', stage: 'output');
      attempt.record(
        'succeeded',
        stage: 'output',
        failure: LiveBackgroundFailure.timeout,
      );
      for (var i = 0; i < 110; i++) {
        attempt.record('succeeded', stage: 'output');
      }
      await _drainDiagnostics();
      expect(h.posts, hasLength(100));
      expect((h.posts.last.data as Map)['sequence'], 100);
      h.repository.dispose();
    },
  );
  for (final status in [401, 403]) {
    test(
      'optional preflight HTTP $status never recovers auth or navigates',
      () async {
        final tokens = _Tokens();
        final observer = AuthHttpObserver();
        final events = <AuthHttpEvent>[];
        final sub = observer.events.listen(events.add);
        final client = ApiClient(
          baseUrl: 'https://api.test',
          tokenStorage: tokens,
          authObserver: observer,
        );
        var requests = 0;
        client.raw.httpClientAdapter = _Adapter((options) async {
          requests++;
          expect(options.headers['Authorization'], 'Bearer access');
          return ResponseBody.fromString(
            '{}',
            status,
            headers: {
              Headers.contentTypeHeader: ['application/json'],
            },
          );
        });
        final repository = LiveBackgroundRuntimeRepository(client);
        await expectLater(
          repository.fetchPreflightSurface(),
          throwsA(anything),
        );
        await Future<void>.delayed(Duration.zero);
        expect(requests, 1);
        expect(tokens.refreshReads, 0);
        expect(events, isEmpty);
        repository.dispose();
        await sub.cancel();
        observer.dispose();
      },
    );
  }
  test(
    'preflight auth scope is rechecked after held token read before dispatch',
    () async {
      final tokens = _HeldTokens();
      var current = true;
      var dispatched = 0;
      final client = ApiClient(
        baseUrl: 'https://api.test',
        tokenStorage: tokens,
      );
      client.raw.httpClientAdapter = _Adapter((options) async {
        dispatched++;
        return ResponseBody.fromString(
          jsonEncode(liveBackgroundPreflightTestPayload()),
          200,
        );
      });
      final repository = LiveBackgroundRuntimeRepository(
        client,
        isCurrent: () => current,
      );
      final pending = expectLater(
        repository.fetchPreflightSurface(),
        throwsA(anything),
      );
      await tokens.entered.future;
      current = false;
      tokens.token.complete('new-scope-token');
      await pending;
      expect(dispatched, 0);
      repository.dispose();
    },
  );
  test(
    'preflight flag cannot suppress ordinary endpoint forbidden navigation',
    () async {
      final observer = AuthHttpObserver();
      final events = <AuthHttpEvent>[];
      final sub = observer.events.listen(events.add);
      final client = ApiClient(
        baseUrl: 'https://api.test',
        tokenStorage: _Tokens(),
        authObserver: observer,
      );
      client.raw.httpClientAdapter = _Adapter(
        (options) async => ResponseBody.fromString('{}', 403),
      );
      await expectLater(
        client.raw.get<Object?>(
          '/ordinary',
          options: Options(
            extra: {
              'liveBackgroundPreflight': true,
              'liveBackgroundPreflightIsCurrent': () => true,
            },
          ),
        ),
        throwsA(anything),
      );
      await Future<void>.delayed(Duration.zero);
      expect(events, isNotEmpty);
      await sub.cancel();
      observer.dispose();
    },
  );

  test(
    'preflight consumes actual backend wire; original v1 parser remains compatible',
    () {
      final surface = LiveBackgroundPreflightSurface.fromJson(
        liveBackgroundPreflightTestPayload(),
      );
      expect(surface.text('version.available'), 'Det finns en ny appversion.');
      expect(surface.action('update_app'), 'Uppdatera sidan');
      expect(surface.diagnosticsSchema, 'live_background_diagnostics_v2');
      final v1 = LiveBackgroundSurface.fromJson(
        liveBackgroundBackendV1Payload(),
      );
      expect(v1.actions.keys.toSet(), {
        'retry_effect',
        'retry_surface',
        'refresh_library',
      });
      expect(
        v1.bundle.hash,
        'sha256:abfa59ab0143cd13ce4e08106c6381b284456334db570503b9d61d7914b48c93',
      );
    },
  );
  test(
    'preflight rejects altered copy, extras, partial bundles and invalid actions',
    () {
      final mutations = <void Function(Map<String, dynamic>)>[
        (p) => p['extra'] = true,
        (p) => p['diagnostics_schema'] = 'arbitrary',
        (p) => p['text_bundles'] = [],
        (p) => p['text_bundles'][0]['locale'] = 'en-US',
        (p) => p['text_bundles'][0]['hash'] = 'sha256:${'0' * 64}',
        (p) =>
            p['text_bundles'][0]['texts']['${liveBackgroundPreflightTextPrefix}version.current'] =
                'altered',
        (p) => p['text_bundles'][0]['texts'].remove(
          '${liveBackgroundPreflightTextPrefix}version.current',
        ),
        (p) => p['actions'][0]['extra'] = true,
        (p) => p['actions'][0] = p['actions'][1],
        (p) => p['actions'][0]['action_id'] = 'unknown',
        (p) => p['actions'][0]['label_text_id'] =
            '${liveBackgroundPreflightTextPrefix}version.current',
      ];
      for (final mutate in mutations) {
        final payload = liveBackgroundPreflightTestPayload();
        mutate(payload);
        expect(
          () => LiveBackgroundPreflightSurface.fromJson(payload),
          throwsFormatException,
        );
      }
    },
  );
  test(
    'preceding backend lacks extension while its original v1 controls still load',
    () async {
      final client = ApiClient(
        baseUrl: 'https://api.test',
        tokenStorage: _Tokens(),
      );
      client.raw.httpClientAdapter = _Adapter(
        (request) async => ResponseBody.fromString(
          request.path == LiveBackgroundRuntimeRepository.preflightSurfacePath
              ? '<html>not found</html>'
              : jsonEncode(liveBackgroundBackendV1Payload()),
          request.path == LiveBackgroundRuntimeRepository.preflightSurfacePath
              ? 404
              : 200,
          headers: {
            Headers.contentTypeHeader: ['application/json'],
          },
        ),
      );
      final repository = LiveBackgroundRuntimeRepository(client);
      await expectLater(repository.fetchPreflightSurface(), throwsA(anything));
      expect(
        (await repository.fetchSurface()).action('retry_effect'),
        'Försök igen',
      );
      repository.dispose();
    },
  );
  testWidgets(
    'preflight fetch has total deadline and cancellation separate from v1',
    (tester) async {
      final client = ApiClient(
        baseUrl: 'https://api.test',
        tokenStorage: _Tokens(),
      );
      final held = Completer<ResponseBody>();
      final adapter = _CancellableAdapter(held);
      client.raw.httpClientAdapter = adapter;
      final repository = LiveBackgroundRuntimeRepository(client);
      final pending = expectLater(
        repository.fetchPreflightSurface(),
        throwsA(isA<TimeoutException>()),
      );
      for (var i = 0; i < 10 && adapter.calls == 0; i++) {
        await tester.pump(const Duration(milliseconds: 1));
      }
      await tester.pump(const Duration(seconds: 5));
      await pending;
      expect(adapter.cancelled, isTrue);
      held.complete(
        ResponseBody.fromString(
          jsonEncode(liveBackgroundPreflightTestPayload()),
          200,
        ),
      );
      await tester.pump();
      repository.dispose();
    },
  );

  test(
    'surface consumes delivered copy and rejects missing text/actions',
    () {
      final payload = liveBackgroundTestPayload();
      final surface = LiveBackgroundSurface.fromJson(payload);
      expect(surface.text('action.retry'), 'Försök igen');
      expect(surface.action('refresh_library'), 'Uppdatera bakgrundsbilder');
      ((payload['text_bundles'] as List).single['texts'] as Map).remove(
        '${liveBackgroundTextPrefix}status.failed',
      );
      expect(() => LiveBackgroundSurface.fromJson(payload), throwsStateError);
      final noActions = liveBackgroundTestPayload()..['actions'] = [];
      expect(
        () => LiveBackgroundSurface.fromJson(noActions),
        throwsFormatException,
      );
    },
  );

  test('surface rejects malformed version hash actions and empty copy', () {
    final mutations = <void Function(Map<String, dynamic>)>[
      (p) => p['text_bundles'][0]['version'] = 'wrong',
      (p) => p['text_bundles'][0]['hash'] = 'invalid',
      (p) =>
          p['text_bundles'][0]['texts']['${liveBackgroundTextPrefix}status.failed'] =
              '   ',
      (p) => p['actions'][0]['label_text_id'] =
          '${liveBackgroundTextPrefix}status.active',
      (p) => p['actions'][0]['action_id'] = 'unknown',
      (p) => p['actions'][0]['extra'] = 'invalid',
    ];
    for (final mutate in mutations) {
      final payload = liveBackgroundTestPayload();
      mutate(payload);
      expect(
        () => LiveBackgroundSurface.fromJson(payload),
        throwsFormatException,
      );
    }
  });

  test(
    'scope change during token read cancels diagnostic before dispatch',
    () async {
      final tokens = _HeldTokens();
      final client = ApiClient(
        baseUrl: 'https://api.test',
        tokenStorage: tokens,
      );
      var calls = 0;
      client.raw.httpClientAdapter = _Adapter((request) async {
        calls++;
        return ResponseBody.fromString('', 204);
      });
      var current = true;
      final repo = LiveBackgroundRuntimeRepository(
        client,
        isCurrent: () => current,
      );
      final pending = repo.sendDiagnostic(_safeEvent);
      await tokens.entered.future;
      current = false;
      tokens.token.complete('next-session-token');
      await pending;
      expect(calls, 0);
    },
  );

  test(
    'repository disposal cancels a queued request with held token',
    () async {
      final tokens = _HeldTokens();
      final client = ApiClient(
        baseUrl: 'https://api.test',
        tokenStorage: tokens,
      );
      var calls = 0;
      client.raw.httpClientAdapter = _Adapter((request) async {
        calls++;
        return ResponseBody.fromString('', 204);
      });
      final repo = LiveBackgroundRuntimeRepository(client);
      final pending = repo.sendDiagnostic(_safeEvent);
      await tokens.entered.future;
      repo.dispose();
      tokens.token.complete('next-session-token');
      await pending;
      expect(calls, 0);
    },
  );

  testWidgets(
    'telemetry timeout cancels transport and ignores late completion',
    (tester) async {
      final client = ApiClient(
        baseUrl: 'https://api.test',
        tokenStorage: _Tokens(),
      );
      final response = Completer<ResponseBody>();
      final adapter = _CancellableAdapter(response);
      client.raw.httpClientAdapter = adapter;
      final repo = LiveBackgroundRuntimeRepository(client);
      var completed = false;
      final pending = repo.sendDiagnostic(_safeEvent).then((_) {
        completed = true;
      });
      for (var i = 0; i < 10 && adapter.calls == 0; i++) {
        await tester.pump(const Duration(milliseconds: 1));
      }
      expect(adapter.calls, 1);
      await tester.pump(const Duration(seconds: 5));
      await pending;
      expect(completed, isTrue);
      expect(adapter.cancelled, isTrue);
      response.complete(ResponseBody.fromString('', 204));
      for (var i = 0; i < 10 && adapter.calls == 0; i++) {
        await tester.pump(const Duration(milliseconds: 1));
      }
      expect(adapter.calls, 1);
    },
  );

  for (final status in [204, 401, 403, 429, 503]) {
    test(
      'optional diagnostics HTTP $status never refreshes auth or navigates',
      () async {
        final tokens = _Tokens();
        final observer = AuthHttpObserver();
        addTearDown(observer.dispose);
        final authEvents = <AuthHttpEvent>[];
        final subscription = observer.events.listen(authEvents.add);
        addTearDown(subscription.cancel);
        final client = ApiClient(
          baseUrl: 'https://api.test',
          tokenStorage: tokens,
          authObserver: observer,
        );
        final requests = <RequestOptions>[];
        client.raw.httpClientAdapter = _Adapter((request) async {
          requests.add(request);
          return ResponseBody.fromString(
            status == 204 ? '' : '{}',
            status,
            headers: {
              Headers.contentTypeHeader: ['application/json'],
            },
          );
        });
        final repo = LiveBackgroundRuntimeRepository(client);
        await repo.sendDiagnostic({
          'attempt_id': '00000000-0000-4000-8000-000000000001',
          'sequence': 1,
          'elapsed_ms': 0,
          'stage': 'effect',
          'event': 'started',
          'mode': 'image',
        });
        await Future<void>.delayed(Duration.zero);
        expect(requests, hasLength(1));
        expect(
          requests.single.path,
          LiveBackgroundRuntimeRepository.diagnosticsPath,
        );
        expect(requests.single.headers['Authorization'], 'Bearer access');
        expect(requests.single.sendTimeout, const Duration(seconds: 5));
        expect(requests.single.receiveTimeout, const Duration(seconds: 5));
        expect(tokens.refreshReads, 0);
        expect(authEvents, isEmpty);
      },
    );
  }

  test(
    'diagnostics correlate retry/start with exactly one safe terminal',
    () async {
      final repo = LiveBackgroundTestRepository();
      final attempt = repo.beginAttempt(
        mode: 'image',
        stage: 'effect',
        retry: true,
      );
      attempt.finish(
        'failed',
        failure: LiveBackgroundFailure.moduleReloadRequired,
      );
      attempt.finish('succeeded');
      expect(repo.events.map((e) => e['event']), [
        'retry',
        'started',
        'failed',
      ]);
      expect(repo.events.map((e) => e['sequence']), [1, 2, 3]);
      expect(repo.events.map((e) => e['attempt_id']).toSet(), hasLength(1));
      expect(repo.events.last['failure'], 'module_reload_required');
      for (final event in repo.events) {
        expect(
          event.keys.toSet().difference({
            'attempt_id',
            'sequence',
            'elapsed_ms',
            'stage',
            'event',
            'mode',
            'failure',
          }),
          isEmpty,
        );
      }
    },
  );

  test(
    'last valid surface survives same-session failure and clears on identity change',
    () async {
      final repo = LiveBackgroundTestRepository();
      final container = ProviderContainer(
        overrides: [
          authSessionScopeProvider.overrideWithValue(
            const AuthSessionScope.authenticated(
              userId: 'teacher-1',
              generation: 1,
            ),
          ),
          liveBackgroundRuntimeRepositoryProvider.overrideWithValue(repo),
        ],
      );
      addTearDown(container.dispose);
      final subscription = container.listen(
        liveBackgroundSurfaceProvider,
        (_, _) {},
      );
      addTearDown(subscription.close);
      final first = await container
          .read(liveBackgroundSurfaceProvider.notifier)
          .future;
      repo.failure = StateError('private-surface-error');
      await container.read(liveBackgroundSurfaceProvider.notifier).reload();
      expect(container.read(liveBackgroundSurfaceProvider).hasError, isTrue);
      expect(
        container.read(liveBackgroundSurfaceProvider).valueOrNull,
        same(first),
      );
      container.updateOverrides([
        authSessionScopeProvider.overrideWithValue(
          const AuthSessionScope.authenticated(
            userId: 'teacher-2',
            generation: 2,
          ),
        ),
        liveBackgroundRuntimeRepositoryProvider.overrideWithValue(repo),
      ]);
      await expectLater(
        container.read(liveBackgroundSurfaceProvider.notifier).future,
        throwsStateError,
      );
      expect(container.read(liveBackgroundSurfaceProvider).valueOrNull, isNull);
    },
  );
}

class LiveBackgroundTestRepository extends LiveBackgroundRuntimeRepository {
  LiveBackgroundTestRepository()
    : super(ApiClient(baseUrl: 'https://api.test', tokenStorage: _Tokens()));
  Object? failure;
  Object? warningFailure;
  int fetchCalls = 0;
  final events = <Map<String, Object?>>[];
  @override
  Future<LiveBackgroundSurface> fetchSurface() async {
    fetchCalls += 1;
    final error = failure;
    if (error != null) throw error;
    return LiveBackgroundSurface.fromJson(liveBackgroundTestPayload());
  }

  @override
  Future<LiveBackgroundFallbackWarningSurface> fetchFallbackWarningSurface({
    CancelToken? cancelToken,
  }) async {
    final error = warningFailure;
    if (error != null) throw error;
    return LiveBackgroundFallbackWarningSurface.fromJson(
      liveBackgroundFallbackWarningTestPayload(),
    );
  }

  @override
  Future<void> sendDiagnostic(Map<String, Object?> event) async =>
      events.add(Map.of(event));
}

Map<String, dynamic> liveBackgroundFallbackWarningTestPayload() {
  const id = 'media_system.live_background.fallback_warning.v1';
  const textId =
      'media_system.live_background.fallback_warning.raw_camera_room_visible';
  final texts = <String, String>{
    textId:
        'Bakgrundseffekten fungerar inte. Kameran fortsätter utan effekt. Ditt rum kan nu synas för deltagarna.',
  };
  final unsigned = <String, Object>{
    'bundle_id': id,
    'locale': 'sv-SE',
    'texts': texts,
    'version': 'catalog_v1',
  };
  return {
    'surface_id': id,
    'bundle_id': id,
    'text_bundles': [
      {
        ...unsigned,
        'hash': 'sha256:${sha256.convert(utf8.encode(jsonEncode(unsigned)))}',
      },
    ],
  };
}

const _safeEvent = <String, Object?>{
  'attempt_id': '00000000-0000-4000-8000-000000000001',
  'sequence': 1,
  'elapsed_ms': 0,
  'stage': 'effect',
  'event': 'started',
  'mode': 'image',
};

class _HeldTokens extends _Tokens {
  final entered = Completer<void>();
  final token = Completer<String?>();
  @override
  Future<String?> readAccessToken() {
    entered.complete();
    return token.future;
  }
}

Future<void> _drainDiagnostics() async {
  for (var i = 0; i < 30; i++) {
    await Future<void>.delayed(Duration.zero);
  }
}

class _V2Harness {
  _V2Harness({
    int surfaceStatus = 200,
    Map<String, dynamic>? surfacePayload,
    int diagnosticStatus = 204,
  }) {
    final client = ApiClient(baseUrl: 'https://api.test', tokenStorage: tokens);
    client.raw.httpClientAdapter = _Adapter((options) async {
      if (options.path ==
          LiveBackgroundRuntimeRepository.preflightSurfacePath) {
        return ResponseBody.fromString(
          jsonEncode(surfacePayload ?? liveBackgroundPreflightTestPayload()),
          surfaceStatus,
          headers: {
            Headers.contentTypeHeader: ['application/json'],
          },
        );
      }
      posts.add(options);
      return ResponseBody.fromString(
        diagnosticStatus == 204 ? '' : '{}',
        diagnosticStatus,
        headers: {
          Headers.contentTypeHeader: ['application/json'],
        },
      );
    });
    repository = LiveBackgroundRuntimeRepository(
      client,
      runtimeMetadata: () => metadata,
    );
  }
  final tokens = _Tokens();
  final posts = <RequestOptions>[];
  final metadata = LiveBackgroundRuntimeMetadata.fromUserAgent(
    'Mozilla/5.0 (Windows NT 10.0) Chrome/141.0.0.0 Edg/141.0.0.0',
    buildCommit: 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
    buildNumber: '123',
  );
  late final LiveBackgroundRuntimeRepository repository;
}

class _CancellableAdapter implements HttpClientAdapter {
  _CancellableAdapter(this.response);
  final Completer<ResponseBody> response;
  int calls = 0;
  bool cancelled = false;
  @override
  void close({bool force = false}) {}
  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? stream,
    Future<void>? cancelFuture,
  ) {
    calls++;
    cancelFuture?.then((_) {
      cancelled = true;
    });
    return response.future;
  }
}

class _Tokens extends TokenStorage {
  int refreshReads = 0;
  @override
  Future<String?> readAccessToken() async => 'access';
  @override
  Future<String?> readRefreshToken() async {
    refreshReads += 1;
    return 'refresh';
  }
}

class _Adapter implements HttpClientAdapter {
  _Adapter(this.handler);
  final Future<ResponseBody> Function(RequestOptions) handler;
  @override
  void close({bool force = false}) {}
  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future<void>? cancelFuture,
  ) => handler(options);
}

Map<String, dynamic> liveBackgroundTestPayload() => {
  'surface_id': 'media_system.live_background.controls.v1',
  'bundle_id': 'media_system.live_background.v1',
  'actions': [
    for (final action in ['retry_effect', 'retry_surface'])
      {
        'action_id': action,
        'label_text_id': '${liveBackgroundTextPrefix}action.retry',
      },
    {
      'action_id': 'refresh_library',
      'label_text_id': '${liveBackgroundTextPrefix}action.refresh_library',
    },
  ],
  'text_bundles': [
    {
      'bundle_id': 'media_system.live_background.v1',
      'locale': 'sv-SE',
      'version': 'catalog_v1',
      'hash':
          'sha256:0000000000000000000000000000000000000000000000000000000000000000',
      'texts': jsonDecode(_catalogFixture),
    },
  ],
};

const _catalogFixture = r'''{
  "media_system.live_background.title": "Bakgrundsbilder",
  "media_system.live_background.action.none": "Ingen effekt",
  "media_system.live_background.action.camera": "Kamera",
  "media_system.live_background.action.blur": "Bakgrundsoskärpa",
  "media_system.live_background.action.image": "Bakgrundsbild",
  "media_system.live_background.action.retry": "Försök igen",
  "media_system.live_background.action.refresh_library": "Uppdatera bakgrundsbilder",
  "media_system.live_background.tooltip.none": "Visa kameran utan effekt",
  "media_system.live_background.tooltip.blur": "Gör bakgrunden oskarp",
  "media_system.live_background.tooltip.image": "Visa vald bild som bakgrund",
  "media_system.live_background.helper.none": "Utan effekter",
  "media_system.live_background.helper.image": "Bild bakom dig",
  "media_system.live_background.status.none": "Ingen bakgrundseffekt är aktiv.",
  "media_system.live_background.status.library_loading": "Hämtar bakgrundsbilder…",
  "media_system.live_background.status.image_loading": "Laddar bakgrundsbild…",
  "media_system.live_background.status.processor_loading": "Förbereder bakgrundseffekt…",
  "media_system.live_background.status.prepared": "Bakgrundseffekten är vald. Slå på kameran för att använda den.",
  "media_system.live_background.status.active": "Bakgrundseffekten är aktiv.",
  "media_system.live_background.status.blur_active": "Bakgrundsoskärpa är aktiv.",
  "media_system.live_background.status.image_active": "Bakgrundsbilden är aktiv.",
  "media_system.live_background.status.failed": "Bakgrundseffekten kunde inte starta. Försök igen.",
  "media_system.live_background.status.camera_fallback": "Kameran fortsätter utan bakgrundseffekt.",
  "media_system.live_background.status.camera_off": "Kameran är avstängd.",
  "media_system.live_background.status.unsupported": "Bakgrundseffekter är inte tillgängliga här.",
  "media_system.live_background.status.blur_unavailable": "Bakgrundsoskärpa är inte tillgänglig här.",
  "media_system.live_background.status.image_unavailable": "Bakgrundsbild är inte tillgänglig här.",
  "media_system.live_background.status.library_failed": "Bakgrundsbilderna kunde inte hämtas. Försök igen.",
  "media_system.live_background.status.surface_failed": "Kontrollerna för bakgrundseffekter kunde inte hämtas. Försök igen.",
  "media_system.live_background.status.preparing": "Förbereder bakgrund…",
  "media_system.live_background.status.ready": "Bakgrunden är förberedd.",
  "media_system.live_background.status.preparation_failed": "Bakgrunden kunde inte förberedas. Du kan försöka aktivera den igen.",
  "media_system.live_background.status.reload_required": "Bakgrundseffekten kunde inte laddas. Ladda om sidan när lektionen är avslutad och försök igen.",
  "media_system.live_background.state.active": "Aktiv",
  "media_system.live_background.state.selected": "Vald",
  "media_system.live_background.state.inactive": "Inte aktiv",
  "media_system.live_background.state.busy": "Ändras",
  "media_system.live_background.state.changing": "Ändrar…",
  "media_system.live_background.state.unavailable": "Inte tillgänglig här"
}''';

Map<String, dynamic> liveBackgroundPreflightTestPayload() =>
    jsonDecode(r'''
{"surface_id":"media_system.live_background.preflight.v1","bundle_id":"media_system.live_background.preflight.v1","text_bundles":[{"bundle_id":"media_system.live_background.preflight.v1","locale":"sv-SE","version":"catalog_v1","hash":"sha256:0b474c4d42dfc55adc8aaf89f6608c795e3b008b86f0a34a1b5dd81bfb0f2ed9","texts":{"media_system.live_background.preflight.version.title":"Appversion","media_system.live_background.preflight.version.checking":"Kontrollerar appversion…","media_system.live_background.preflight.version.current":"Appversionen är aktuell.","media_system.live_background.preflight.version.available":"Det finns en ny appversion.","media_system.live_background.preflight.version.unknown":"Appversionen kunde inte kontrolleras. Du kan fortsätta med kamera och mikrofon.","media_system.live_background.preflight.version.defer_live":"Uppdatera sidan när lektionen är avslutad.","media_system.live_background.preflight.version.defer_unsaved":"Spara eller avbryt dina ändringar innan du uppdaterar sidan.","media_system.live_background.preflight.version.defer_busy":"Vänta tills den pågående åtgärden är klar innan du uppdaterar sidan.","media_system.live_background.preflight.version.updating":"Uppdaterar sidan…","media_system.live_background.preflight.version.reload_failed":"Sidan kunde inte uppdateras. Försök igen när det är säkert att lämna sidan.","media_system.live_background.preflight.action.check_version":"Kontrollera igen","media_system.live_background.preflight.action.update_app":"Uppdatera sidan","media_system.live_background.preflight.action.retry_surface":"Försök igen","media_system.live_background.preflight.observation.camera_off":"Slå på kameran för att kontrollera bakgrundseffekten.","media_system.live_background.preflight.observation.none":"Ingen bakgrundseffekt är vald.","media_system.live_background.preflight.observation.checking":"Kontrollerar bakgrundseffekten…","media_system.live_background.preflight.observation.observed":"Bakgrundseffekten bearbetar kamerabilden.","media_system.live_background.preflight.observation.stale":"Bakgrundseffekten behöver kontrolleras igen.","media_system.live_background.preflight.observation.failed":"Bakgrundseffekten kunde inte kontrolleras. Du kan fortsätta utan effekt och försöka igen.","media_system.live_background.preflight.observation.stalled":"Bakgrundseffekten har slutat bearbeta kamerabilden. Du kan fortsätta utan effekt och försöka igen."}}],"diagnostics_schema":"live_background_diagnostics_v2","actions":[{"action_id":"check_version","label_text_id":"media_system.live_background.preflight.action.check_version"},{"action_id":"update_app","label_text_id":"media_system.live_background.preflight.action.update_app"},{"action_id":"retry_preflight_surface","label_text_id":"media_system.live_background.preflight.action.retry_surface"}]}
''')
        as Map<String, dynamic>;

Map<String, dynamic> liveBackgroundBackendV1Payload() =>
    jsonDecode(r'''
{"surface_id":"media_system.live_background.controls.v1","bundle_id":"media_system.live_background.v1","text_bundles":[{"bundle_id":"media_system.live_background.v1","locale":"sv-SE","version":"catalog_v1","hash":"sha256:abfa59ab0143cd13ce4e08106c6381b284456334db570503b9d61d7914b48c93","texts":{"media_system.live_background.title":"Bakgrundsbilder","media_system.live_background.action.none":"Ingen effekt","media_system.live_background.action.camera":"Kamera","media_system.live_background.action.blur":"Bakgrundsoskärpa","media_system.live_background.action.image":"Bakgrundsbild","media_system.live_background.action.retry":"Försök igen","media_system.live_background.action.refresh_library":"Uppdatera bakgrundsbilder","media_system.live_background.tooltip.none":"Visa kameran utan effekt","media_system.live_background.tooltip.blur":"Gör bakgrunden oskarp","media_system.live_background.tooltip.image":"Visa vald bild som bakgrund","media_system.live_background.helper.none":"Utan effekter","media_system.live_background.helper.image":"Bild bakom dig","media_system.live_background.status.none":"Ingen bakgrundseffekt är aktiv.","media_system.live_background.status.library_loading":"Hämtar bakgrundsbilder…","media_system.live_background.status.image_loading":"Laddar bakgrundsbild…","media_system.live_background.status.processor_loading":"Förbereder bakgrundseffekt…","media_system.live_background.status.prepared":"Bakgrundseffekten är vald. Slå på kameran för att använda den.","media_system.live_background.status.active":"Bakgrundseffekten är aktiv.","media_system.live_background.status.blur_active":"Bakgrundsoskärpa är aktiv.","media_system.live_background.status.image_active":"Bakgrundsbilden är aktiv.","media_system.live_background.status.failed":"Bakgrundseffekten kunde inte starta. Försök igen.","media_system.live_background.status.camera_fallback":"Kameran fortsätter utan bakgrundseffekt.","media_system.live_background.status.camera_off":"Kameran är avstängd.","media_system.live_background.status.unsupported":"Bakgrundseffekter är inte tillgängliga här.","media_system.live_background.status.blur_unavailable":"Bakgrundsoskärpa är inte tillgänglig här.","media_system.live_background.status.image_unavailable":"Bakgrundsbild är inte tillgänglig här.","media_system.live_background.status.library_failed":"Bakgrundsbilderna kunde inte hämtas. Försök igen.","media_system.live_background.status.surface_failed":"Kontrollerna för bakgrundseffekter kunde inte hämtas. Försök igen.","media_system.live_background.status.preparing":"Förbereder bakgrund…","media_system.live_background.status.ready":"Bakgrunden är förberedd.","media_system.live_background.status.preparation_failed":"Bakgrunden kunde inte förberedas. Du kan försöka aktivera den igen.","media_system.live_background.status.reload_required":"Bakgrundseffekten kunde inte laddas. Ladda om sidan när lektionen är avslutad och försök igen.","media_system.live_background.state.active":"Aktiv","media_system.live_background.state.selected":"Vald","media_system.live_background.state.inactive":"Inte aktiv","media_system.live_background.state.busy":"Ändras","media_system.live_background.state.changing":"Ändrar…","media_system.live_background.state.unavailable":"Inte tillgänglig här"}}],"actions":[{"action_id":"retry_effect","label_text_id":"media_system.live_background.action.retry"},{"action_id":"retry_surface","label_text_id":"media_system.live_background.action.retry"},{"action_id":"refresh_library","label_text_id":"media_system.live_background.action.refresh_library"}]}
''')
        as Map<String, dynamic>;
