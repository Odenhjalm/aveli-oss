import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/features/studio/application/studio_providers.dart';
import 'package:aveli/features/studio/data/offer_campaign_repository.dart';
import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/features/studio/data/studio_repository.dart';
import 'package:aveli/features/studio/presentation/teacher_home_page.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';

import '../../widgets/support/teacher_home_screenshot_support.dart';

ResponseBody _json(Object? value, {int status = 200}) {
  return ResponseBody.fromString(
    jsonEncode(value),
    status,
    headers: {
      Headers.contentTypeHeader: ['application/json'],
    },
  );
}

Map<String, Object?> _status(
  String state, {
  Map<String, Object?>? video,
  String? failureReason,
}) => <String, Object?>{
  'state': state,
  'video': video,
  'blocked_reason': null,
  'failure_reason': failureReason,
};

const _videoUrl =
    'https://storage.test/storage/v1/object/public/public-media/media/m-1/playback/hls/index.m3u8';

Future<SpecialOfferVideoPick?> _pickVideo() async => SpecialOfferVideoPick(
  name: 'film.mp4',
  size: 4,
  mimeType: 'video/mp4',
  data: Uint8List.fromList(const [1, 2, 3, 4]),
);

class _Backend {
  _Backend({required this.statuses});

  final List<Map<String, Object?>> statuses;
  final calls = <String>[];

  Future<ResponseBody> handle(RequestOptions options) async {
    final uri = options.uri.toString();
    if (options.method == 'GET' &&
        options.path == '/api/teachers/offer-campaigns') {
      return _json(const <String, Object?>{'items': []});
    }
    if (options.path.contains('/video') ||
        options.path.contains('/media-assets/') ||
        uri.startsWith('https://storage.test/upload')) {
      calls.add(
        '${options.method} ${uri.startsWith('https://storage.test') ? 'storage' : options.path}',
      );
    }
    if (options.method == 'POST' &&
        options.path ==
            '/api/teachers/special-offers/offer-1/video/upload-url') {
      return _json(<String, Object?>{
        'media_asset_id': 'm-1',
        'asset_state': 'pending_upload',
        'upload_session_id': 'm-1',
        'upload_endpoint': 'https://storage.test/upload/m-1',
        'upload_method': 'PUT',
        'upload_headers': const <String, String>{},
        'expires_at': '2026-11-02T20:00:00Z',
        'completion_endpoint': '/api/media-assets/m-1/upload-completion',
      });
    }
    if (options.method == 'PUT' && uri.startsWith('https://storage.test')) {
      return _json(const <String, Object?>{});
    }
    if (options.method == 'POST' &&
        options.path == '/api/media-assets/m-1/upload-completion') {
      return _json(const <String, Object?>{
        'media_asset_id': 'm-1',
        'asset_state': 'uploaded',
      });
    }
    if (options.method == 'GET' &&
        options.path == '/api/teachers/special-offers/offer-1/video/status') {
      final next = statuses.length > 1 ? statuses.removeAt(0) : statuses.first;
      return _json(next);
    }
    if (options.method == 'DELETE' &&
        options.path == '/api/teachers/special-offers/offer-1/video') {
      return _json(_status('none'));
    }
    return _json(const <String, Object?>{});
  }
}

Future<void> _pump(
  WidgetTester tester, {
  required _Backend backend,
  Map<String, Object?>? video,
}) async {
  tester.view.physicalSize = const Size(1100, 2600);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
  final client = ApiClient(
    baseUrl: 'http://localhost',
    tokenStorage: FakeTokenStorage(),
  );
  client.raw.httpClientAdapter = StubAdapter(backend.handle);
  final offer = SpecialOfferExecutionState.fromResponse(<String, Object?>{
    ...offerPayloadForScreenshot(checkoutReady: true),
    'video': video,
  });
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        testAuthOverride(),
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'http://localhost',
            subscriptionsEnabled: false,
          ),
        ),
        apiClientProvider.overrideWithValue(client),
        appRenderInputsProvider.overrideWith(
          (ref) async => testAppRenderInputs,
        ),
        studioRepositoryProvider.overrideWithValue(
          StudioRepository(client: client),
        ),
        offerCampaignRepositoryProvider.overrideWithValue(
          OfferCampaignRepository(client: client),
        ),
        studioCoursesProvider.overrideWith((ref) async => const []),
        teacherSpecialOfferExecutionProvider.overrideWith((ref) async => offer),
      ],
      child: const MaterialApp(
        home: TeacherHomeScreen(specialOfferVideoPicker: _pickVideo),
      ),
    ),
  );
  await tester.pumpAndSettle();
  drainNetworkImageExceptions(tester);
  final expand = find.byKey(
    const ValueKey<String>('special-offer-expand-button'),
  );
  await tester.ensureVisible(expand);
  await tester.tap(expand);
  await tester.pumpAndSettle();
  drainNetworkImageExceptions(tester);
}

Future<void> _tapKey(WidgetTester tester, String key) async {
  final finder = find.byKey(ValueKey(key));
  await tester.ensureVisible(finder);
  await tester.tap(finder);
  await tester.pump();
}

String _statusText(WidgetTester tester) => tester
    .widget<Text>(find.byKey(const ValueKey('special-offer-video-status')))
    .data!;

void main() {
  setUpAll(() {
    TestWidgetsFlutterBinding.ensureInitialized();
    HttpOverrides.global = ScreenshotHttpOverrides(screenshotPlaceholderPng());
  });
  tearDownAll(() => HttpOverrides.global = null);

  testWidgets(
    'upload runs upload-url, bytes and completion in order and polls to ready',
    (tester) async {
      final backend = _Backend(
        statuses: [
          _status('processing'),
          _status(
            'ready',
            video: <String, Object?>{
              'media_id': 'm-1',
              'state': 'ready',
              'resolved_url': _videoUrl,
            },
          ),
        ],
      );
      await _pump(tester, backend: backend);
      expect(
        find.byKey(const ValueKey('special-offer-key-art-upload-button')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('special-offer-video-remove-button')),
        findsNothing,
      );

      await _tapKey(tester, 'special-offer-video-upload-button');
      await tester.pumpAndSettle();
      expect(backend.calls, [
        'POST /api/teachers/special-offers/offer-1/video/upload-url',
        'PUT storage',
        'POST /api/media-assets/m-1/upload-completion',
      ]);
      expect(
        _statusText(tester),
        'Videon bearbetas — det kan ta några minuter',
      );

      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
      expect(
        _statusText(tester),
        'Videon bearbetas — det kan ta några minuter',
      );
      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
      expect(_statusText(tester), 'Videon är klar och visas på erbjudandet');

      final polls = backend.calls.where((c) => c.endsWith('/video/status'));
      expect(polls, hasLength(2));
      await tester.pump(const Duration(seconds: 15));
      await tester.pumpAndSettle();
      expect(
        backend.calls.where((c) => c.endsWith('/video/status')),
        hasLength(2),
        reason: 'polling stops at ready',
      );
    },
  );

  testWidgets('a rejected video shows the backend reason in Swedish', (
    tester,
  ) async {
    final backend = _Backend(
      statuses: [
        _status(
          'rejected',
          failureReason: 'special_offer_video_moderation_rejected',
        ),
      ],
    );
    await _pump(tester, backend: backend);
    await _tapKey(tester, 'special-offer-video-upload-button');
    await tester.pumpAndSettle();
    await tester.pump(const Duration(seconds: 5));
    await tester.pumpAndSettle();
    expect(
      _statusText(tester),
      'Videon avvisades: innehållet godkändes inte. Välj en annan video.',
    );
  });

  testWidgets('remove calls DELETE and says the video is gone', (tester) async {
    final backend = _Backend(statuses: [_status('ready')]);
    await _pump(
      tester,
      backend: backend,
      video: <String, Object?>{
        'media_id': 'm-1',
        'state': 'ready',
        'resolved_url': _videoUrl,
      },
    );
    await _tapKey(tester, 'special-offer-video-remove-button');
    await tester.pumpAndSettle();
    expect(backend.calls, [
      'DELETE /api/teachers/special-offers/offer-1/video',
    ]);
    expect(_statusText(tester), 'Videon är borttagen');
  });
}
