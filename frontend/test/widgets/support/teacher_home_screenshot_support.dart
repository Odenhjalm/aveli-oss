library;

import 'dart:async';
import 'dart:io';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';

const AppRenderInputs testAppRenderInputs = AppRenderInputs(
  brand: BrandRenderInputs(
    logo: BrandLogoRenderInput(resolvedUrl: 'https://cdn.test/logo.png'),
  ),
  ui: UiRenderInputs(
    backgrounds: UiBackgroundRenderInputs(
      defaultBackground: UiBackgroundRenderInput(
        resolvedUrl: 'https://cdn.test/default.jpg',
      ),
      lesson: UiBackgroundRenderInput(
        resolvedUrl: 'https://cdn.test/lesson.jpg',
      ),
      observatory: UiBackgroundRenderInput(
        resolvedUrl: 'https://cdn.test/observatory.jpg',
      ),
    ),
  ),
);

class FakeTokenStorage implements TokenStorage {
  @override
  Future<void> clear({int? expectedSessionRevision}) async {}

  @override
  Future<String?> readAccessToken() async => null;

  @override
  Future<String?> readRefreshToken() async => null;

  @override
  Future<void> saveTokens({
    required String accessToken,
    required String refreshToken,
    bool Function()? shouldAcceptSession,
    int? expectedSessionRevision,
  }) async {}

  @override
  Future<void> updateAccessToken(String accessToken) async {}
}

class _TestAuthController extends AuthController {
  factory _TestAuthController() {
    final tokenStorage = FakeTokenStorage();
    final client = ApiClient(
      baseUrl: 'http://localhost',
      tokenStorage: tokenStorage,
    );
    return _TestAuthController._(AuthRepository(client, tokenStorage));
  }

  _TestAuthController._(AuthRepository repository)
    : super(repository, AuthHttpObserver());

  @override
  Future<void> loadSession({bool hydrateProfile = true}) async {}
}

Override testAuthOverride() =>
    authControllerProvider.overrideWith((ref) => _TestAuthController());

class StubAdapter implements HttpClientAdapter {
  StubAdapter(this._handler);

  final Future<ResponseBody> Function(RequestOptions options) _handler;

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future? cancelFuture,
  ) {
    return _handler(options);
  }
}

void drainNetworkImageExceptions(WidgetTester tester) {
  Object? exception;
  while ((exception = tester.takeException()) != null) {
    if (exception is NetworkImageLoadException) {
      continue;
    }
    if (exception.toString().startsWith('Multiple exceptions')) {
      continue;
    }
    throw exception!;
  }
}

Map<String, Object?> offerPayloadForScreenshot({
  required bool checkoutReady,
  bool usableImage = true,
  String usableImageSourceKind = 'generated',
  bool usablePackageDescription = true,
  String packageDescriptionSourceKind = 'selected_generated',
  bool generationContextStale = false,
  bool? compositeCurrent,
  bool? commerceMappingCurrent,
  bool? campaignReady,
}) {
  final resolvedCompositeCurrent = compositeCurrent ?? checkoutReady;
  final resolvedCommerceCurrent = commerceMappingCurrent ?? checkoutReady;
  final resolvedCampaignReady = campaignReady ?? checkoutReady;
  return <String, Object?>{
    'special_offer_id': 'offer-1',
    'active_output_id': 'output-1',
    'active_media_asset_id': 'media-1',
    'active_compositor_version': 'landscape_luxury_hybrid_v1',
    'active_output_width': 1600,
    'active_output_height': 1000,
    'active_output_aspect_ratio': 1.6,
    'state_hash': 'hash-1',
    'product_title': 'Tarotresan – hela paketet',
    'product_description':
        'Fyra kurser som tar dig från första kortet till egen läsning.',
    'product_tagline': 'Hela resan, ett pris',
    'attempt_id': null,
    'status': null,
    'text_id': null,
    'source_count': 1,
    'overwrite_applied': false,
    'image_current': resolvedCompositeCurrent,
    'image_required': !resolvedCompositeCurrent,
    'usable_image': usableImage,
    'usable_image_source_kind': usableImageSourceKind,
    'image_failure_reason': usableImage ? null : 'special_offer_image_missing',
    'usable_package_description': usablePackageDescription,
    'package_description_source_kind': packageDescriptionSourceKind,
    'package_failure_reason': usablePackageDescription
        ? null
        : 'special_offer_package_description_missing',
    'generation_context_stale': generationContextStale,
    'composite_current': resolvedCompositeCurrent,
    'composite_blocker': resolvedCompositeCurrent
        ? null
        : 'special_offer_composite_stale',
    'commerce_mapping_current': resolvedCommerceCurrent,
    'campaign_ready': resolvedCampaignReady,
    'blocker_codes': <String>[
      if (!usableImage) 'special_offer_image_missing_or_invalid',
      if (!usablePackageDescription)
        'special_offer_package_description_missing_or_invalid',
      if (!resolvedCompositeCurrent) 'special_offer_composite_stale',
      if (!resolvedCommerceCurrent) 'special_offer_commerce_mapping_stale',
    ],
    'advisory_codes': <String>[
      if (generationContextStale) 'generation_context_stale',
    ],
    'primary_blocker': !usableImage
        ? 'special_offer_image_missing_or_invalid'
        : !usablePackageDescription
        ? 'special_offer_package_description_missing_or_invalid'
        : !resolvedCompositeCurrent
        ? 'special_offer_composite_stale'
        : !resolvedCommerceCurrent
        ? 'special_offer_commerce_mapping_stale'
        : null,
    'price_amount_cents': 349900,
    'price_currency': 'sek',
    'formatted_price': '3 499 kr',
    'sellable': checkoutReady || resolvedCampaignReady,
    'lifecycle_status': 'active',
    'checkout_ready': checkoutReady,
    'activation_ready': checkoutReady,
    'activation_blocked_reason': checkoutReady ? null : 'image_version_stale',
    'prepared': checkoutReady,
    'prepared_at': checkoutReady ? '2026-08-20T10:00:00Z' : null,
    'commerce_status': checkoutReady ? 'checkout_ready' : 'image_version_stale',
    'blocked_reason': checkoutReady ? null : 'image_version_stale',
    'product_title_ready': true,
    'product_description_ready': true,
    'product_surface_ready_for_prepare': true,
    'product_surface_ready_for_discovery': true,
    'course_ids': const ['course-1'],
    'image': <String, Object?>{
      'media_id': 'media-1',
      'state': 'ready',
      'resolved_url': 'https://cdn.test/composite.jpg',
      'compositor_version': 'landscape_luxury_hybrid_v1',
      'output_width': 1600,
      'output_height': 1000,
      'aspect_ratio': 1.6,
    },
    'package_description_current': <String, Object?>{
      'package_description':
          'Tarotresan samlar fyra kurser till en sammanhängande väg. Du börjar '
          'med korten ett och ett och slutar med att läsa för någon annan.',
      'lineage': <String, Object?>{
        'generation_id': 'gen-1',
        'input_hash': 'a' * 64,
        'prompt_template_version':
            'special_offer_package_description_prompt_v1',
      },
    },
  };
}

class ScreenshotHttpOverrides extends HttpOverrides {
  ScreenshotHttpOverrides(this.imageBytes);

  final Uint8List imageBytes;

  @override
  HttpClient createHttpClient(SecurityContext? context) =>
      _FakeHttpClient(imageBytes);
}

class _FakeHttpClient implements HttpClient {
  _FakeHttpClient(this._bytes);

  final Uint8List _bytes;

  @override
  bool autoUncompress = true;
  @override
  Duration idleTimeout = const Duration(seconds: 15);
  @override
  String? userAgent;
  @override
  Duration? connectionTimeout;
  @override
  int? maxConnectionsPerHost;

  @override
  Future<HttpClientRequest> getUrl(Uri url) async => _FakeRequest(_bytes, url);

  @override
  Future<HttpClientRequest> openUrl(String method, Uri url) async =>
      _FakeRequest(_bytes, url);

  @override
  void close({bool force = false}) {}

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _FakeRequest implements HttpClientRequest {
  _FakeRequest(this._bytes, this._url);

  final Uint8List _bytes;
  final Uri _url;

  @override
  final HttpHeaders headers = _FakeHeaders();

  @override
  Uri get uri => _url;

  @override
  Future<HttpClientResponse> close() async => _FakeResponse(_bytes);

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _FakeHeaders implements HttpHeaders {
  @override
  List<String>? operator [](String name) => null;
  @override
  void add(String name, Object value, {bool preserveHeaderCase = false}) {}
  @override
  void set(String name, Object value, {bool preserveHeaderCase = false}) {}
  @override
  String? value(String name) => null;
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _FakeResponse extends Stream<List<int>> implements HttpClientResponse {
  _FakeResponse(this._bytes);

  final Uint8List _bytes;

  @override
  int get statusCode => 200;

  @override
  int get contentLength => _bytes.length;

  @override
  HttpClientResponseCompressionState get compressionState =>
      HttpClientResponseCompressionState.notCompressed;

  @override
  final HttpHeaders headers = _FakeHeaders();

  @override
  StreamSubscription<List<int>> listen(
    void Function(List<int> event)? onData, {
    Function? onError,
    void Function()? onDone,
    bool? cancelOnError,
  }) {
    return Stream<List<int>>.value(_bytes).listen(
      onData,
      onError: onError,
      onDone: onDone,
      cancelOnError: cancelOnError,
    );
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Uint8List screenshotPlaceholderPng() {
  const width = 160;
  const height = 100;
  final pixels = Uint8List(width * height * 4);
  for (var y = 0; y < height; y++) {
    for (var x = 0; x < width; x++) {
      final i = (y * width + x) * 4;
      pixels[i] = 46 + (x * 120) ~/ width;
      pixels[i + 1] = 196 - (y * 90) ~/ height;
      pixels[i + 2] = 182 + (x * 60) ~/ width;
      pixels[i + 3] = 255;
    }
  }
  final raw = <int>[];
  for (var y = 0; y < height; y++) {
    raw.add(0);
    raw.addAll(pixels.sublist(y * width * 4, (y + 1) * width * 4));
  }
  List<int> be32(int v) => [
    (v >> 24) & 0xFF,
    (v >> 16) & 0xFF,
    (v >> 8) & 0xFF,
    v & 0xFF,
  ];
  int crc32(List<int> data) {
    var crc = 0xFFFFFFFF;
    for (final byte in data) {
      crc ^= byte;
      for (var i = 0; i < 8; i++) {
        crc = (crc & 1) != 0 ? (crc >> 1) ^ 0xEDB88320 : crc >> 1;
      }
    }
    return crc ^ 0xFFFFFFFF;
  }

  Uint8List chunk(String type, List<int> data) {
    final out = BytesBuilder();
    out.add(be32(data.length));
    final body = <int>[...type.codeUnits, ...data];
    out.add(body);
    out.add(be32(crc32(body)));
    return out.toBytes();
  }

  final out = BytesBuilder();
  out.add(const [137, 80, 78, 71, 13, 10, 26, 10]);
  out.add(chunk('IHDR', [...be32(width), ...be32(height), 8, 6, 0, 0, 0]));
  out.add(chunk('IDAT', zlib.encode(raw)));
  out.add(chunk('IEND', const []));
  return out.toBytes();
}
