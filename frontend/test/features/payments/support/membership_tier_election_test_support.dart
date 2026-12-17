import 'dart:async';
import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/onboarding/data/onboarding_diagnostics.dart';
import '../../../support/onboarding_recovery_text_fixture.dart';
import 'package:aveli/features/payments/presentation/membership_tier_election_page.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/theme/light_theme.dart';

import '../../../widgets/support/teacher_home_screenshot_support.dart'
    show FakeTokenStorage, StubAdapter;

const electionFreeEntry = EntryState(
  canEnterApp: false,
  onboardingState: EntryOnboardingState.incomplete,
  onboardingCompleted: false,
  membershipActive: true,
  needsOnboarding: true,
  needsPayment: false,
  role: 'learner',
  onboardingUi: recoveryTextFixture,
);

const electionPaidEntry = EntryState(
  canEnterApp: false,
  onboardingState: EntryOnboardingState.incomplete,
  onboardingCompleted: false,
  membershipActive: false,
  needsOnboarding: true,
  needsPayment: true,
  role: 'learner',
);

const measuredElectionOffers = <String, dynamic>{
  'offers': [
    {
      'amount_minor': 13000,
      'currency': 'sek',
      'interval': 'month',
      'interval_count': 1,
    },
    {
      'amount_minor': 130000,
      'currency': 'sek',
      'interval': 'year',
      'interval_count': 1,
    },
  ],
};

class ElectionAuthController extends AuthController {
  ElectionAuthController(ApiClient client, FakeTokenStorage storage)
    : super(AuthRepository(client, storage), AuthHttpObserver()) {
    state = state.copyWith(entryState: electionFreeEntry);
  }

  EntryState? nextEntry = electionFreeEntry;
  int refreshCalls = 0;

  @override
  Future<void> loadSession({bool hydrateProfile = true}) async {}

  @override
  Future<EntryState?> refreshEntryState() async {
    refreshCalls += 1;
    return nextEntry;
  }
}

class ElectionHarness {
  ElectionHarness({
    this.config = const AppConfig(
      apiBaseUrl: 'http://localhost',
      subscriptionsEnabled: true,
    ),
    this.offers = measuredElectionOffers,
  }) {
    client = ApiClient(baseUrl: 'http://localhost', tokenStorage: storage);
    auth = ElectionAuthController(client, storage);
    client.raw.httpClientAdapter = StubAdapter((options) async {
      requests.add(options);
      if (options.path == '/membership-tier-election') {
        if (onElection != null) await onElection!(options);
        return response({});
      }
      if (options.path == '/api/billing/membership-offers') {
        offerReads += 1;
        if (onOffers != null) return await onOffers!(options);
        return response(offers);
      }
      return response({});
    });
    router = GoRouter(
      routes: [
        GoRoute(
          path: '/',
          builder: (_, _) => const MembershipTierElectionPage(),
        ),
        GoRoute(
          path: '/create-profile',
          builder: (_, _) => const Scaffold(body: Text('Skapa profil')),
        ),
        GoRoute(
          path: '/checkout/membership',
          builder: (_, _) => const Scaffold(body: Text('Medlemsbetalning')),
        ),
        GoRoute(
          path: '/home',
          builder: (_, _) => const Scaffold(body: Text('Hem')),
        ),
      ],
    );
  }

  final AppConfig config;
  final Map<String, dynamic> offers;
  final storage = FakeTokenStorage();
  late final ApiClient client;
  late final ElectionAuthController auth;
  late final GoRouter router;
  final requests = <RequestOptions>[];
  int offerReads = 0;
  Future<void> Function(RequestOptions)? onElection;
  Future<ResponseBody> Function(RequestOptions)? onOffers;

  static ResponseBody response(Object data, {int status = 200}) =>
      ResponseBody.fromString(
        jsonEncode(data),
        status,
        headers: {
          Headers.contentTypeHeader: ['application/json'],
        },
      );

  Widget app({
    List<Override> overrides = const [],
    GlobalKey? captureKey,
    double textScale = 1,
    bool renderImages = false,
  }) => ProviderScope(
    overrides: [
      onboardingDiagnosticSenderProvider.overrideWithValue((_) async {}),
      appConfigProvider.overrideWithValue(config),
      apiClientProvider.overrideWithValue(client),
      authControllerProvider.overrideWith((ref) => auth),
      if (!renderImages) ...[
        brandLogoRenderInputProvider.overrideWith(
          (ref) => Completer<BrandLogoRenderInput>().future,
        ),
        uiBackgroundRenderInputProvider.overrideWith(
          (ref, key) => Completer<UiBackgroundRenderInput>().future,
        ),
      ],
      ...overrides,
    ],
    child: MaterialApp.router(
      theme: buildLightTheme(),
      routerConfig: router,
      builder: (context, child) {
        final content = MediaQuery(
          data: MediaQuery.of(
            context,
          ).copyWith(textScaler: TextScaler.linear(textScale)),
          child: child!,
        );
        return captureKey == null
            ? content
            : RepaintBoundary(key: captureKey, child: content);
      },
    ),
  );

  void dispose() {
    router.dispose();
    client.raw.close(force: true);
  }
}
