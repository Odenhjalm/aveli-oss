import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:aveli/features/onboarding/data/profile_notice.dart';
import 'package:aveli/features/onboarding/data/onboarding_diagnostics.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:webview_flutter_platform_interface/webview_flutter_platform_interface.dart'
    hide X509Certificate;

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/data/models/profile.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/widgets/brand_header.dart';
import 'package:aveli/widgets/base_page.dart';

const Map<int, Size> iphoneScreenshotViewports = <int, Size>{
  320: Size(320, 693),
  375: Size(375, 812),
  390: Size(390, 844),
  430: Size(430, 932),
};

const AppRenderInputs testAppRenderInputs = AppRenderInputs(
  brand: BrandRenderInputs(
    logo: BrandLogoRenderInput(resolvedUrl: 'https://assets.test/logo.png'),
  ),
  ui: UiRenderInputs(
    backgrounds: UiBackgroundRenderInputs(
      defaultBackground: UiBackgroundRenderInput(
        resolvedUrl: 'https://assets.test/default-background.png',
      ),
      lesson: UiBackgroundRenderInput(
        resolvedUrl: 'https://assets.test/lesson-background.png',
      ),
      observatory: UiBackgroundRenderInput(
        resolvedUrl: 'https://assets.test/observatory-background.png',
      ),
    ),
  ),
);

Profile testProfile({String displayName = 'Aveli User'}) {
  return Profile(
    id: 'user-1',
    email: 'demo-b4c9a28@example.invalid',
    createdAt: DateTime.utc(2024, 1, 1),
    updatedAt: DateTime.utc(2024, 1, 2),
    displayName: displayName,
    bio: 'Layout test profile',
  );
}

const EntryState testEntryState = EntryState(
  canEnterApp: true,
  onboardingState: EntryOnboardingState.completed,
  onboardingCompleted: true,
  membershipActive: true,
  needsOnboarding: false,
  needsPayment: false,
  role: 'learner',
);

List<Override> appShellTestOverrides({
  AppConfig config = const AppConfig(
    apiBaseUrl: 'https://api.test',
    subscriptionsEnabled: false,
  ),
}) {
  return [
    onboardingDiagnosticSenderProvider.overrideWithValue((_) async {}),
    profileNoticeProvider.overrideWith(
      (ref) async => const ProfileNotice(
        textVersion: 'notice-layout-fixture',
        title: 'Din profil blir synlig för andra',
        body: 'Syntetisk information om profilens namn, bild och presentation.',
      ),
    ),
    appConfigProvider.overrideWithValue(config),
    appRenderInputsProvider.overrideWith((ref) async => testAppRenderInputs),
    brandLogoRenderInputProvider.overrideWith(
      (ref) async => testAppRenderInputs.brand.logo,
    ),
    uiBackgroundRenderInputProvider.overrideWith((ref, key) async {
      return switch (key) {
        UiBackgroundRenderInputKey.defaultBackground =>
          testAppRenderInputs.ui.backgrounds.defaultBackground,
        UiBackgroundRenderInputKey.lesson =>
          testAppRenderInputs.ui.backgrounds.lesson,
        UiBackgroundRenderInputKey.observatory =>
          testAppRenderInputs.ui.backgrounds.observatory,
      };
    }),
  ];
}

class TestAuthController extends AuthController {
  TestAuthController({
    Profile? profile,
    EntryState? entryState = testEntryState,
    bool hasStoredToken = true,
  }) : super(TestAuthRepository(profile: profile), AuthHttpObserver()) {
    state = AuthState(
      profile: profile,
      entryState: entryState,
      hasStoredToken: hasStoredToken,
    );
  }

  int loadSessionCalls = 0;
  int createProfileCalls = 0;
  int completeWelcomeCalls = 0;

  @override
  Future<void> loadSession({bool hydrateProfile = true}) async {
    loadSessionCalls += 1;
  }

  @override
  Future<void> createProfile({
    required String displayName,
    String? bio,
    String? referralCode,
    String? invitationCode,
    String? profileNoticeTextVersion,
  }) async {
    createProfileCalls += 1;
    state = state.copyWith(
      profile: testProfile().copyWith(displayName: displayName, bio: bio),
    );
  }

  @override
  Future<void> completeWelcome() async {
    completeWelcomeCalls += 1;
  }
}

class TestAuthRepository implements AuthRepository {
  TestAuthRepository({Profile? profile}) : profile = profile ?? testProfile();

  Profile profile;

  @override
  Future<void> login({required String email, required String password}) async {}

  @override
  Future<void> register({
    required String email,
    required String password,
  }) async {}

  @override
  Future<void> continueInvitation({
    required String token,
    bool Function()? shouldAcceptSession,
  }) async {}

  @override
  Future<List<PendingInvitation>> getPendingInvitations() async => [];

  @override
  Future<void> acceptPendingInvitation({
    required String invitationId,
    bool Function()? shouldAcceptSession,
  }) async {}

  @override
  Future<void> requestInvitationPasswordReset({
    required String email,
    required String invitationToken,
  }) async {}

  @override
  Future<String?> resetPasswordWithContinuation({
    required String token,
    required String newPassword,
  }) async => null;

  @override
  Future<void> activateInvitation({
    required String token,
    required String password,
    bool Function()? shouldAcceptSession,
  }) async {}

  @override
  Future<void> sendVerificationEmail(String email) async {}

  @override
  Future<void> verifyEmail(String token) async {}

  @override
  Future<void> requestPasswordReset(String email) async {}

  @override
  Future<void> resetPassword({
    required String token,
    required String newPassword,
  }) async {}

  @override
  Future<Profile> getCurrentProfile() async => profile;

  @override
  Future<Profile> createProfile({
    required String displayName,
    String? bio,
    String? profileNoticeTextVersion,
  }) {
    profile = profile.copyWith(displayName: displayName, bio: bio);
    return Future<Profile>.value(profile);
  }

  @override
  Future<void> completeWelcome() async {}

  @override
  Future<void> redeemReferral({required String code}) async {}

  @override
  Future<void> redeemInvitation({required String code}) async {}

  @override
  Future<InvitationEntryResponse> getInvitationEntryState(String token) async {
    return const InvitationEntryResponse(
      valid: false,
      expired: false,
      redeemed: false,
      requiresAuth: false,
      email: '',
      teacherDisplayName: '',
      hasMembership: false,
      hasCourseAccess: false,
    );
  }

  @override
  Future<void> logout() async {}

  @override
  Future<String?> currentToken() async => 'token';
}

void setIphoneViewport(WidgetTester tester, Size size) {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
}

void resetIphoneViewport(WidgetTester tester) {
  tester.view.resetPhysicalSize();
  tester.view.resetDevicePixelRatio();
}

Future<void> settleLayout(WidgetTester tester) async {
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 50));
  await tester.pump(const Duration(milliseconds: 120));
}

void expectNoUnexpectedFlutterErrors(
  WidgetTester tester, {
  required String context,
}) {
  final errors = <Object>[];
  Object? exception;
  while ((exception = tester.takeException()) != null) {
    errors.add(exception!);
  }
  expect(
    errors,
    isEmpty,
    reason: '$context\n${errors.map((error) => error.toString()).join('\n')}',
  );
}

void expectHorizontallyInsideViewport(
  WidgetTester tester,
  Finder finder, {
  required double width,
  required String reason,
  double tolerance = 0.5,
}) {
  expect(finder, findsAtLeastNWidgets(1), reason: reason);
  final rect = tester.getRect(finder.first);
  expect(rect.left, greaterThanOrEqualTo(-tolerance), reason: reason);
  expect(rect.right, lessThanOrEqualTo(width + tolerance), reason: reason);
}

Future<void> expectReachable(
  WidgetTester tester,
  Finder finder, {
  required String reason,
}) async {
  expect(finder, findsAtLeastNWidgets(1), reason: reason);
  await tester.ensureVisible(finder.first);
  await tester.pump();
  expect(finder, findsAtLeastNWidgets(1), reason: reason);
}

Future<void> expectKeyboardSafeCta(
  WidgetTester tester, {
  required Finder field,
  required Finder cta,
  required String reason,
}) async {
  await tester.showKeyboard(field.first);
  await tester.pump();
  await expectReachable(tester, cta, reason: reason);
}

void expectBrandHeaderStable(
  WidgetTester tester, {
  required double width,
  required String context,
}) {
  final header = find.byType(BrandHeader);
  expect(header, findsOneWidget, reason: context);
  expectHorizontallyInsideViewport(
    tester,
    header,
    width: width,
    reason: '$context BrandHeader stays inside viewport',
  );

  final title = find.descendant(
    of: header,
    matching: find.byWidgetPredicate(
      (widget) =>
          widget is Text &&
          widget.maxLines == 1 &&
          widget.overflow == TextOverflow.ellipsis,
      description: 'ellipsized one-line BrandHeader title',
    ),
  );
  if (title.evaluate().isNotEmpty) {
    expectHorizontallyInsideViewport(
      tester,
      title,
      width: width,
      reason: '$context title stays inside viewport',
    );
  }
}

void expectLegalFooterReachable(
  WidgetTester tester, {
  required String context,
}) {
  expect(find.text('Terms of Service'), findsOneWidget, reason: context);
  expect(find.text('Privacy Policy'), findsOneWidget, reason: context);
  expect(find.text('Data Deletion'), findsOneWidget, reason: context);
}

void expectLegalFooterInPageScroll(
  WidgetTester tester, {
  required String context,
}) {
  expectLegalFooterReachable(tester, context: context);
  final legalLinks = find.byType(LegalLinks);
  expect(legalLinks, findsOneWidget, reason: context);
  expect(
    find.ancestor(of: legalLinks, matching: find.byType(SingleChildScrollView)),
    findsOneWidget,
    reason: '$context is page-owned scroll content',
  );
}

void expectNoLegalFooter(WidgetTester tester, {required String context}) {
  expect(find.byType(LegalLinks), findsNothing, reason: context);
  expect(find.text('Terms of Service'), findsNothing, reason: context);
  expect(find.text('Privacy Policy'), findsNothing, reason: context);
  expect(find.text('Data Deletion'), findsNothing, reason: context);
}

class TestImageHttpOverrides extends HttpOverrides {
  TestImageHttpOverrides();

  static final Uint8List transparentPng = base64Decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAYAAADED76LAAAAD0lEQVR4nGP4TwAwjAwFAIS1/wF0QtmAAAAAAElFTkSuQmCC',
  );

  @override
  HttpClient createHttpClient(SecurityContext? context) {
    return _TestImageHttpClient();
  }
}

class _TestImageHttpClient implements HttpClient {
  @override
  bool autoUncompress = true;

  @override
  Duration? connectionTimeout;

  @override
  Duration idleTimeout = const Duration(seconds: 15);

  @override
  int? maxConnectionsPerHost;

  @override
  String? userAgent;

  @override
  void addCredentials(
    Uri url,
    String realm,
    HttpClientCredentials credentials,
  ) {}

  @override
  void addProxyCredentials(
    String host,
    int port,
    String realm,
    HttpClientCredentials credentials,
  ) {}

  @override
  set authenticate(
    Future<bool> Function(Uri url, String scheme, String? realm)? f,
  ) {}

  @override
  set authenticateProxy(
    Future<bool> Function(String host, int port, String scheme, String? realm)?
    f,
  ) {}

  @override
  set badCertificateCallback(
    bool Function(X509Certificate cert, String host, int port)? callback,
  ) {}

  @override
  set connectionFactory(
    Future<ConnectionTask<Socket>> Function(
      Uri url,
      String? proxyHost,
      int? proxyPort,
    )?
    f,
  ) {}

  @override
  void close({bool force = false}) {}

  @override
  Future<HttpClientRequest> delete(String host, int port, String path) =>
      _request();

  @override
  Future<HttpClientRequest> deleteUrl(Uri url) => _request();

  @override
  set findProxy(String Function(Uri url)? f) {}

  @override
  set keyLog(Function(String line)? callback) {}

  @override
  Future<HttpClientRequest> get(String host, int port, String path) =>
      _request();

  @override
  Future<HttpClientRequest> getUrl(Uri url) => _request();

  @override
  Future<HttpClientRequest> head(String host, int port, String path) =>
      _request();

  @override
  Future<HttpClientRequest> headUrl(Uri url) => _request();

  @override
  Future<HttpClientRequest> open(
    String method,
    String host,
    int port,
    String path,
  ) => _request();

  @override
  Future<HttpClientRequest> openUrl(String method, Uri url) => _request();

  @override
  Future<HttpClientRequest> patch(String host, int port, String path) =>
      _request();

  @override
  Future<HttpClientRequest> patchUrl(Uri url) => _request();

  @override
  Future<HttpClientRequest> post(String host, int port, String path) =>
      _request();

  @override
  Future<HttpClientRequest> postUrl(Uri url) => _request();

  @override
  Future<HttpClientRequest> put(String host, int port, String path) =>
      _request();

  @override
  Future<HttpClientRequest> putUrl(Uri url) => _request();

  Future<HttpClientRequest> _request() async => _TestHttpClientRequest();
}

class _TestHttpClientRequest implements HttpClientRequest {
  final _headers = _TestHttpHeaders();

  @override
  Encoding encoding = utf8;

  @override
  bool bufferOutput = true;

  @override
  int contentLength = TestImageHttpOverrides.transparentPng.length;

  @override
  bool followRedirects = true;

  @override
  int maxRedirects = 5;

  @override
  bool persistentConnection = true;

  @override
  final List<Cookie> cookies = <Cookie>[];

  @override
  HttpHeaders get headers => _headers;

  @override
  String get method => 'GET';

  @override
  void abort([Object? exception, StackTrace? stackTrace]) {}

  @override
  void add(List<int> data) {}

  @override
  void addError(Object error, [StackTrace? stackTrace]) {}

  @override
  Future<void> addStream(Stream<List<int>> stream) async {}

  @override
  Future<HttpClientResponse> close() async => _TestHttpClientResponse();

  @override
  Future<void> flush() async {}

  @override
  void write(Object? object) {}

  @override
  void writeAll(Iterable<dynamic> objects, [String separator = '']) {}

  @override
  void writeCharCode(int charCode) {}

  @override
  void writeln([Object? object = '']) {}

  @override
  Uri get uri => Uri.parse('https://assets.test/image.png');

  @override
  HttpConnectionInfo? get connectionInfo => null;

  List<RedirectInfo> get redirects => const <RedirectInfo>[];

  @override
  Future<HttpClientResponse> get done async => _TestHttpClientResponse();
}

class _TestHttpClientResponse extends Stream<List<int>>
    implements HttpClientResponse {
  final _headers = _TestHttpHeaders();

  @override
  int get statusCode => HttpStatus.ok;

  @override
  int get contentLength => TestImageHttpOverrides.transparentPng.length;

  @override
  HttpHeaders get headers => _headers;

  @override
  StreamSubscription<List<int>> listen(
    void Function(List<int> event)? onData, {
    Function? onError,
    void Function()? onDone,
    bool? cancelOnError,
  }) {
    return Stream<List<int>>.fromIterable([
      TestImageHttpOverrides.transparentPng,
    ]).listen(
      onData,
      onError: onError,
      onDone: onDone,
      cancelOnError: cancelOnError,
    );
  }

  @override
  X509Certificate? get certificate => null;

  @override
  HttpClientResponseCompressionState get compressionState =>
      HttpClientResponseCompressionState.notCompressed;

  @override
  HttpConnectionInfo? get connectionInfo => null;

  @override
  List<Cookie> get cookies => const <Cookie>[];

  @override
  Future<Socket> detachSocket() {
    throw UnsupportedError('detachSocket is not used in widget tests');
  }

  @override
  bool get isRedirect => false;

  @override
  bool get persistentConnection => false;

  @override
  String get reasonPhrase => 'OK';

  @override
  Future<HttpClientResponse> redirect([
    String? method,
    Uri? url,
    bool? followLoops,
  ]) async {
    return this;
  }

  @override
  List<RedirectInfo> get redirects => const <RedirectInfo>[];
}

class _TestHttpHeaders implements HttpHeaders {
  final _values = <String, List<String>>{};

  @override
  List<String>? operator [](String name) => _values[name.toLowerCase()];

  @override
  void add(String name, Object value, {bool preserveHeaderCase = false}) {
    _values.putIfAbsent(name.toLowerCase(), () => <String>[]).add('$value');
  }

  @override
  void clear() => _values.clear();

  @override
  void forEach(void Function(String name, List<String> values) action) {
    _values.forEach(action);
  }

  @override
  void noFolding(String name) {}

  @override
  void remove(String name, Object value) {
    _values[name.toLowerCase()]?.remove('$value');
  }

  @override
  void removeAll(String name) {
    _values.remove(name.toLowerCase());
  }

  @override
  void set(String name, Object value, {bool preserveHeaderCase = false}) {
    _values[name.toLowerCase()] = <String>['$value'];
  }

  @override
  String? value(String name) => this[name]?.join(',');

  @override
  bool chunkedTransferEncoding = false;

  @override
  int contentLength = TestImageHttpOverrides.transparentPng.length;

  @override
  ContentType? contentType = ContentType('image', 'png');

  @override
  DateTime? date;

  @override
  DateTime? expires;

  @override
  String? host;

  @override
  DateTime? ifModifiedSince;

  @override
  bool persistentConnection = false;

  @override
  int? port;
}

class TestWebViewPlatform extends WebViewPlatform {
  @override
  PlatformNavigationDelegate createPlatformNavigationDelegate(
    PlatformNavigationDelegateCreationParams params,
  ) {
    return TestPlatformNavigationDelegate(params);
  }

  @override
  PlatformWebViewController createPlatformWebViewController(
    PlatformWebViewControllerCreationParams params,
  ) {
    return TestPlatformWebViewController(params);
  }

  @override
  PlatformWebViewWidget createPlatformWebViewWidget(
    PlatformWebViewWidgetCreationParams params,
  ) {
    return TestPlatformWebViewWidget(params);
  }
}

class TestPlatformNavigationDelegate extends PlatformNavigationDelegate {
  TestPlatformNavigationDelegate(super.params) : super.implementation();

  @override
  Future<void> setOnNavigationRequest(
    NavigationRequestCallback onNavigationRequest,
  ) async {}
}

class TestPlatformWebViewController extends PlatformWebViewController {
  TestPlatformWebViewController(super.params) : super.implementation();

  @override
  Future<void> setJavaScriptMode(JavaScriptMode javaScriptMode) async {}

  @override
  Future<void> setPlatformNavigationDelegate(
    PlatformNavigationDelegate handler,
  ) async {}

  @override
  Future<void> loadRequest(LoadRequestParams params) async {}
}

class TestPlatformWebViewWidget extends PlatformWebViewWidget {
  TestPlatformWebViewWidget(super.params) : super.implementation();

  @override
  Widget build(BuildContext context) {
    return const ColoredBox(
      key: ValueKey<String>('test-webview-placeholder'),
      color: Color(0xFFEDEFF2),
      child: Center(child: Text('Checkout WebView')),
    );
  }
}
