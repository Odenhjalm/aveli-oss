import 'dart:async';
import 'package:aveli/features/classrooms/data/live_classroom_join_funnel_repository.dart';
import 'package:aveli/features/classrooms/application/classroom_entry_view_provider.dart';
import 'package:aveli/features/classrooms/data/classroom_entry_view_repository.dart';
import 'package:aveli/features/classrooms/data/classroom_invitation.dart';
import 'package:aveli/features/classrooms/presentation/classroom_page.dart';
import 'package:aveli/features/invitations/presentation/live_lesson_invitation.dart';
import 'package:aveli/core/routing/auth_redirect.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/config/beta_flags.dart';
import 'package:aveli/core/bootstrap/boot_log.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/core/routing/app_router.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/hash_url_hygiene.dart';
import 'package:aveli/core/routing/route_decision_trace.dart';
import 'package:aveli/core/routing/route_media_policy.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/routing/route_session.dart';
import 'package:aveli/shared/navigation/main_menu_destination.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/auth/presentation/new_password_page.dart';
import 'package:aveli/features/landing/presentation/legal/data_deletion_page.dart';
import 'package:aveli/features/landing/presentation/legal/privacy_page.dart';
import 'package:aveli/features/landing/presentation/legal/terms_page.dart';
import 'package:aveli/shared/media/runtime/ambient_media_runtime_controller.dart';

class _RouterHarness extends ConsumerWidget {
  const _RouterHarness();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final router = ref.watch(appRouterProvider);
    return MaterialApp.router(routerConfig: router);
  }
}

final _testAppRouterProvider = Provider<GoRouter>((ref) {
  final notifier = ref.watch(appRouterNotifierProvider);
  late final GoRouter router;
  router = GoRouter(
    initialLocation: ref.watch(_testInitialLocationProvider),
    refreshListenable: notifier,
    redirect: (context, state) => notifier.handleRedirect(state, router: router),
    routes: [
      GoRoute(
        path: RoutePath.boot,
        name: AppRoute.boot,
        builder: (context, _) => const SizedBox.shrink(),
      ),
      GoRoute(
        path: RoutePath.landingRoot,
        name: AppRoute.landingRoot,
        builder: (context, _) => const SizedBox.shrink(),
      ),
      GoRoute(
        path: RoutePath.landing,
        name: AppRoute.landing,
        builder: (context, _) =>
            const SizedBox.shrink(key: ValueKey('menu-origin')),
      ),
      for (final path in [RoutePath.qualityAssurance, RoutePath.journey])
        GoRoute(path: path, builder: (context, _) => const SizedBox.shrink()),
      GoRoute(
        path: RoutePath.login,
        name: AppRoute.login,
        builder: (context, _) => const SizedBox.shrink(),
      ),
      GoRoute(
        path: RoutePath.signup,
        name: AppRoute.signup,
        builder: (context, _) => const SizedBox.shrink(),
      ),
      GoRoute(
        path: RoutePath.invite,
        name: AppRoute.invite,
        builder: (context, _) => const SizedBox.shrink(),
      ),
      GoRoute(
        path: RoutePath.invitations,
        name: AppRoute.invitations,
        builder: (context, _) =>
            const SizedBox(key: ValueKey('pending-invitations')),
      ),
      GoRoute(
        path: RoutePath.tierElection,
        name: AppRoute.tierElection,
        builder: (context, _) => const SizedBox(key: ValueKey('tier-election')),
      ),
      GoRoute(
        path: RoutePath.resetPassword,
        name: AppRoute.resetPassword,
        builder: (context, state) => _ResetPasswordTokenProbe(
          page: NewPasswordPage(token: state.uri.queryParameters['token']),
        ),
      ),
      GoRoute(
        path: RoutePath.home,
        name: AppRoute.home,
        builder: (context, _) => const SizedBox.shrink(),
      ),
      GoRoute(
        path: RoutePath.profile,
        name: AppRoute.profile,
        builder: (context, _) => const SizedBox(key: ValueKey('profile')),
      ),
      GoRoute(
        path: RoutePath.course,
        name: AppRoute.course,
        builder: (context, _) => const SizedBox.shrink(),
      ),
      GoRoute(
        path: RoutePath.classroom,
        name: AppRoute.classroom,
        builder: (context, _) => const SizedBox(key: ValueKey('classroom')),
      ),
      GoRoute(
        path: RoutePath.specialOffer,
        name: AppRoute.specialOffer,
        builder: (context, _) => const SizedBox(key: ValueKey('special-offer')),
      ),
      GoRoute(
        path: RoutePath.assessmentAttempt,
        name: AppRoute.assessmentAttempt,
        builder: (context, state) => Text(
          'attempt-target:${state.pathParameters['id']}',
          textDirection: TextDirection.ltr,
        ),
      ),
      GoRoute(
        path: RoutePath.credentialVerify,
        name: AppRoute.credentialVerify,
        builder: (context, _) =>
            const SizedBox(key: ValueKey('credential-verify')),
      ),
      GoRoute(
        path: RoutePath.teacherProfile,
        name: AppRoute.teacherProfile,
        builder: (context, _) =>
            const SizedBox(key: ValueKey('teacher-profile')),
      ),
      GoRoute(
        path: RoutePath.createProfile,
        name: AppRoute.createProfile,
        builder: (context, _) => const SizedBox.shrink(),
      ),
      GoRoute(
        path: RoutePath.welcome,
        name: AppRoute.welcome,
        builder: (context, _) => const SizedBox.shrink(),
      ),
      GoRoute(
        path: RoutePath.checkoutMembership,
        name: AppRoute.checkoutMembership,
        builder: (context, _) => const SizedBox.shrink(),
      ),
      GoRoute(
        path: RoutePath.checkoutSpecialOfferAcquisition,
        name: AppRoute.checkoutSpecialOfferAcquisition,
        builder: (context, _) =>
            const SizedBox(key: ValueKey('special-offer-acquisition-checkout')),
      ),
      GoRoute(
        path: RoutePath.checkout,
        name: AppRoute.checkout,
        builder: (context, _) => const SizedBox(key: ValueKey('checkout-web')),
      ),
      GoRoute(
        path: RoutePath.profileSubscription,
        name: AppRoute.profileSubscription,
        builder: (context, _) =>
            const SizedBox(key: ValueKey('profile-subscription')),
      ),
      GoRoute(
        path: RoutePath.sellerVisibility,
        name: AppRoute.sellerVisibility,
        builder: (context, _) => const SizedBox(key: ValueKey('seller-visibility')),
      ),
      GoRoute(
        path: RoutePath.settings,
        name: AppRoute.settings,
        builder: (context, _) => const SizedBox(key: ValueKey('settings')),
      ),
      GoRoute(
        path: RoutePath.subscribe,
        name: AppRoute.subscribe,
        redirect: (context, state) => RoutePath.checkoutMembership,
        builder: (context, _) => const SizedBox.shrink(),
      ),
      GoRoute(
        path: RoutePath.checkoutSuccess,
        name: AppRoute.checkoutSuccess,
        builder: (context, _) => const SizedBox.shrink(),
      ),
      GoRoute(
        path: RoutePath.checkoutReturn,
        name: AppRoute.checkoutReturn,
        builder: (context, _) => const SizedBox.shrink(),
      ),
      GoRoute(
        path: RoutePath.checkoutHostedCancel,
        name: AppRoute.checkoutHostedCancel,
        builder: (context, _) => const SizedBox.shrink(),
      ),
      GoRoute(
        path: RoutePath.checkoutCancel,
        name: AppRoute.checkoutCancel,
        builder: (context, _) => const SizedBox.shrink(),
      ),
      GoRoute(
        path: RoutePath.booking,
        name: AppRoute.booking,
        builder: (context, _) => const SizedBox(key: ValueKey('booking')),
      ),
      GoRoute(
        path: RoutePath.privacy,
        name: AppRoute.privacy,
        builder: (context, _) => const PrivacyPage(),
      ),
      GoRoute(
        path: RoutePath.terms,
        name: AppRoute.terms,
        builder: (context, _) => const TermsPage(),
      ),
      GoRoute(
        path: RoutePath.dataDeletion,
        name: AppRoute.dataDeletion,
        builder: (context, _) => const DataDeletionPage(),
      ),
      GoRoute(
        path: RoutePath.teacherHome,
        name: AppRoute.teacherHome,
        builder: (context, _) => const SizedBox(key: ValueKey('teacher')),
      ),
      GoRoute(
        path: RoutePath.teacherEditor,
        name: AppRoute.teacherEditor,
        builder: (context, _) =>
            const SizedBox(key: ValueKey('teacher-editor')),
      ),
      GoRoute(
        path: RoutePath.studio,
        name: AppRoute.studio,
        builder: (context, _) => const SizedBox(key: ValueKey('studio')),
      ),
      GoRoute(
        path: RoutePath.studioProfile,
        name: AppRoute.studioProfile,
        builder: (context, _) =>
            const SizedBox(key: ValueKey('studio-profile')),
      ),
      GoRoute(
        path: RoutePath.admin,
        name: AppRoute.admin,
        builder: (context, _) => const SizedBox(key: ValueKey('admin')),
      ),
      GoRoute(
        path: RoutePath.adminOperators,
        name: AppRoute.adminOperators,
        builder: (context, _) =>
            const SizedBox(key: ValueKey('admin-operators')),
      ),
      GoRoute(
        path: RoutePath.adminUsers,
        name: AppRoute.adminUsers,
        builder: (context, _) => const SizedBox(key: ValueKey('admin-users')),
      ),
      GoRoute(
        path: RoutePath.adminMedia,
        name: AppRoute.adminMedia,
        builder: (context, _) => const SizedBox(key: ValueKey('admin-media')),
      ),
      GoRoute(
        path: RoutePath.adminSettings,
        name: AppRoute.adminSettings,
        builder: (context, _) =>
            const SizedBox(key: ValueKey('admin-settings')),
      ),
    ],
  );
  return router;
});

final _testInitialLocationProvider = Provider<String>((ref) {
  return RoutePath.landing;
});

class _ResetPasswordTokenProbe extends StatelessWidget {
  const _ResetPasswordTokenProbe({required this.page});

  final NewPasswordPage page;

  @override
  Widget build(BuildContext context) {
    return Text(
      'reset-token:${page.token ?? '<missing>'}',
      textDirection: TextDirection.ltr,
    );
  }
}

class _LegalRouteCase {
  const _LegalRouteCase({
    required this.label,
    required this.path,
    required this.pageType,
  });

  final String label;
  final String path;
  final Type pageType;
}

const _legalRouteCases = [
  _LegalRouteCase(
    label: 'privacy',
    path: RoutePath.privacy,
    pageType: PrivacyPage,
  ),
  _LegalRouteCase(label: 'terms', path: RoutePath.terms, pageType: TermsPage),
  _LegalRouteCase(
    label: 'data deletion',
    path: RoutePath.dataDeletion,
    pageType: DataDeletionPage,
  ),
];

Future<GoRouter> _pumpHarness(
  WidgetTester tester,
  RouteSessionSnapshot session, {
  String initialLocation = RoutePath.landing,
  AveliBetaFlags betaFlags = const AveliBetaFlags.failClosed(),
  AppConfig? appConfig,
  StateProvider<RouteSessionSnapshot>? changingSession,
}) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        appConfigProvider.overrideWithValue(
          appConfig ??
              AppConfig(
                apiBaseUrl: 'https://example.test',
                subscriptionsEnabled: true,
                betaFlags: betaFlags,
              ),
        ),
        if (changingSession == null)
          routeSessionSnapshotProvider.overrideWithValue(session)
        else
          routeSessionSnapshotProvider.overrideWith(
            (ref) => ref.watch(changingSession),
          ),
        _testInitialLocationProvider.overrideWithValue(initialLocation),
        appRouterProvider.overrideWith(
          (ref) => ref.watch(_testAppRouterProvider),
        ),
      ],
      child: const _RouterHarness(),
    ),
  );

  final container = ProviderScope.containerOf(
    tester.element(find.byType(_RouterHarness)),
  );
  return container.read(appRouterProvider);
}

Map<String, Object?> _requiredBootEvent(
  List<Map<String, Object?>> events,
  String eventName,
) {
  return events.firstWhere(
    (event) => event['event_name'] == eventName,
    orElse: () => fail('missing boot event $eventName'),
  );
}

Map<String, Object?> _eventData(Map<String, Object?> event) {
  return event['data'] as Map<String, Object?>;
}

Map<String, Object?> _lastRouteDecisionTraceData() {
  final events = AveliObservability.eventsSnapshot(
    category: ObservabilityCategory.routing,
  );
  return _eventData(
    events.lastWhere(
      (event) => event['event_name'] == 'routing.route_decision_trace',
      orElse: () => fail('missing route decision trace'),
    ),
  );
}

Map<String, Object?> _routeDecisionTraceForInput(String inputRoutePath) {
  final events = AveliObservability.eventsSnapshot(
    category: ObservabilityCategory.routing,
  );
  return _eventData(
    events.lastWhere(
      (event) {
        if (event['event_name'] != 'routing.route_decision_trace') return false;
        final inputState =
            _eventData(event)['input_state']! as Map<String, Object?>;
        return inputState['input_route_path'] == inputRoutePath;
      },
      orElse: () => fail('missing route decision trace for $inputRoutePath'),
    ),
  );
}

bool _traceNamesCondition(Map<String, Object?> trace, String id) {
  final conditions = trace['evaluated_conditions']! as List<Object?>;
  return conditions.any(
    (condition) => (condition as Map<String, Object?>)['condition'] == id,
  );
}

bool _hasEvaluatedCondition(
  Map<String, Object?> trace,
  String id,
  bool result,
) {
  final conditions = trace['evaluated_conditions']! as List<Object?>;
  return conditions.any((condition) {
    final map = condition as Map<String, Object?>;
    return map['condition'] == id && map['result'] == result;
  });
}

int _eventSequence(List<Map<String, Object?>> events, String eventName) {
  return _requiredBootEvent(events, eventName)['sequence'] as int;
}

void main() {
  const externalTestFlightBetaFlags = AveliBetaFlags(
    buildChannel: AveliBetaFlags.testFlightBetaChannel,
    iosBeta: true,
    purchasesEnabled: false,
    premiumContentEnabled: false,
    teacherToolsEnabled: false,
    adminToolsEnabled: false,
    betaApiBaseUrl: 'https://studio.example.invalid',
  );

  const internalIosValidationFlags = AveliBetaFlags(
    buildChannel: AveliBetaFlags.internalValidationChannel,
    iosBeta: true,
    purchasesEnabled: false,
    premiumContentEnabled: false,
    teacherToolsEnabled: false,
    adminToolsEnabled: false,
    betaApiBaseUrl: 'https://studio.example.invalid',
  );

  const freeLearnerIosConfig = AppConfig(
    apiBaseUrl: 'https://example.test',
    subscriptionsEnabled: true,
    releasePosture: 'free_learner',
    iosRuntime: true,
  );

  const storeKitValidationIosConfig = AppConfig(
    apiBaseUrl: 'https://example.test',
    subscriptionsEnabled: true,
    releasePosture: 'storekit_membership_validation',
    iosRuntime: true,
    betaFlags: AveliBetaFlags(
      buildChannel: '',
      iosBeta: false,
      purchasesEnabled: true,
      premiumContentEnabled: false,
      teacherToolsEnabled: false,
      adminToolsEnabled: false,
    ),
  );

  const storeKitPremiumUiValidationIosConfig = AppConfig(
    apiBaseUrl: 'https://example.test',
    subscriptionsEnabled: true,
    releasePosture: 'storekit_premium_ui_validation',
    iosRuntime: true,
    betaFlags: AveliBetaFlags(
      buildChannel: '',
      iosBeta: false,
      purchasesEnabled: true,
      premiumContentEnabled: true,
      teacherToolsEnabled: false,
      adminToolsEnabled: false,
    ),
  );

  const storeKitFullReviewIosConfig = AppConfig(
    apiBaseUrl: 'https://example.test',
    subscriptionsEnabled: true,
    releasePosture: 'storekit_full_review',
    iosRuntime: true,
    betaFlags: AveliBetaFlags(
      buildChannel: '',
      iosBeta: false,
      purchasesEnabled: true,
      premiumContentEnabled: true,
      teacherToolsEnabled: false,
      adminToolsEnabled: false,
    ),
  );

  const storeKitFullOpenProductionValidationIosConfig = AppConfig(
    apiBaseUrl: 'https://example.test',
    subscriptionsEnabled: true,
    releasePosture: 'storekit_full_open_production_validation',
    iosRuntime: true,
    betaFlags: AveliBetaFlags(
      buildChannel: '',
      iosBeta: false,
      purchasesEnabled: true,
      premiumContentEnabled: true,
      teacherToolsEnabled: false,
      adminToolsEnabled: false,
    ),
  );

  const unauthenticated = RouteSessionSnapshot(
    entryState: null,
    isEntryStateLoading: false,
  );

  const entryLoading = RouteSessionSnapshot(
    entryState: null,
    isEntryStateLoading: true,
  );

  const completedEntry = RouteSessionSnapshot(
    entryState: EntryState(
      canEnterApp: true,
      onboardingState: EntryOnboardingState.completed,
      onboardingCompleted: true,
      membershipActive: true,
      needsOnboarding: false,
      needsPayment: false,
      role: 'learner',
    ),
    isEntryStateLoading: false,
  );

  const reactivationEligibleEntry = RouteSessionSnapshot(
    entryState: EntryState(
      canEnterApp: true,
      onboardingState: EntryOnboardingState.completed,
      onboardingCompleted: true,
      membershipActive: true,
      needsOnboarding: false,
      needsPayment: false,
      role: 'learner',
      membership: EntryMembership(
        isActive: true,
        lifecycleState: EntryMembershipLifecycleState.canceledActiveUntilExpiry,
        futureBillingState: EntryMembershipFutureBillingState.noMoreBilling,
        status: 'canceled',
        source: 'purchase',
        provider: 'stripe',
        providerSubscriptionId: 'sub_canceled',
        canReactivate: true,
      ),
    ),
    isEntryStateLoading: false,
  );

  const paymentNeeded = RouteSessionSnapshot(
    entryState: EntryState(
      canEnterApp: false,
      onboardingState: EntryOnboardingState.completed,
      onboardingCompleted: true,
      membershipActive: false,
      needsOnboarding: false,
      needsPayment: true,
      role: 'learner',
    ),
    isEntryStateLoading: false,
  );

  testWidgets('Seller privacy requires identity and survives sign-in', (tester) async {
    final changing = StateProvider<RouteSessionSnapshot>((ref) => unauthenticated);
    final router = await _pumpHarness(tester, unauthenticated,
      changingSession: changing, initialLocation: RoutePath.sellerVisibility);
    await tester.pumpAndSettle();
    expect(router.routeInformationProvider.value.uri.path, RoutePath.login);
    expect(readAuthRedirect(router.routeInformationProvider.value.uri), RoutePath.sellerVisibility);
    final container = ProviderScope.containerOf(tester.element(find.byType(_RouterHarness)));
    container.read(changing.notifier).state = paymentNeeded;
    await tester.pumpAndSettle();
    expect(router.routeInformationProvider.value.uri.path, RoutePath.sellerVisibility);
    expect(find.byKey(const ValueKey('seller-visibility')), findsOneWidget);
  });

  testWidgets('Expired membership permits only the withdrawal route within settings', (tester) async {
    final session = RouteSessionSnapshot(
      isEntryStateLoading: false,
      entryState: EntryState.fromJson({
        ...paymentNeeded.entryState!.toJson(),
        'needs_tier_election': true,
        'has_live_lesson_invitation': true,
      }),
    );
    final router = await _pumpHarness(tester, session,
      initialLocation: RoutePath.sellerVisibility);
    await tester.pumpAndSettle();
    expect(router.routeInformationProvider.value.uri.path, RoutePath.sellerVisibility);
    router.go(RoutePath.settings);
    await tester.pumpAndSettle();
    expect(router.routeInformationProvider.value.uri.path, isNot(RoutePath.settings));
    router.go(Uri(path: RoutePath.boot,
      queryParameters: {'redirect': RoutePath.sellerVisibility}).toString());
    await tester.pumpAndSettle();
    expect(router.routeInformationProvider.value.uri.path, RoutePath.sellerVisibility);
  });

  testWidgets(
    'registered live invitation opens Home and preserves the email destination',
    (tester) async {
      final guest = RouteSessionSnapshot(
        isEntryStateLoading: false,
        entryState: EntryState.fromJson({
          ...paymentNeeded.entryState!.toJson(),
          'has_live_lesson_invitation': true,
        }),
      );
      final router = await _pumpHarness(
        tester,
        guest,
        initialLocation: RoutePath.boot,
      );
      await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
      final email = Uri(
        path: RoutePath.invitations,
        queryParameters: const {
          'live_lesson': 'd4891c6c-d3d6-5063-8637-4fa622af4e63',
        },
      );
      router.go(
        Uri(
          path: RoutePath.boot,
          queryParameters: {'redirect': email.toString()},
        ).toString(),
      );
      await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri, email);
      router.go('/classrooms/89b67954-e304-53c0-8b89-138ae3d2027b');
      await tester.pumpAndSettle();
      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.checkoutMembership,
      );
    },
  );

  testWidgets('new buyer reaches package checkout without a tier election', (
    tester,
  ) async {
    final session = RouteSessionSnapshot(
      isEntryStateLoading: false,
      entryState: EntryState.fromJson({
        ...paymentNeeded.entryState!.toJson(),
        'needs_tier_election': true,
      }),
    );
    final target = Uri(
      path: RoutePath.checkoutSpecialOfferAcquisition,
      queryParameters: const {
        'special_offer_id': 'offer-1',
        'acquisition_intent_id': 'intent-1',
        'acquisition_intent_token': 'token-1',
        'expected_quote_id': 'quote-1',
      },
    ).toString();
    final router = await _pumpHarness(
      tester,
      session,
      initialLocation: Uri(
        path: RoutePath.boot,
        queryParameters: {'redirect': target},
      ).toString(),
    );
    await tester.pumpAndSettle();
    expect(router.routeInformationProvider.value.uri.toString(), target);
    expect(
      find.byKey(const ValueKey('special-offer-acquisition-checkout')),
      findsOneWidget,
    );
    router.go(RoutePath.home);
    await tester.pumpAndSettle();
    expect(
      router.routeInformationProvider.value.uri.path,
      RoutePath.tierElection,
    );
  });

  testWidgets('package checkout retains authentication and onboarding guards', (
    tester,
  ) async {
    final target = Uri(
      path: RoutePath.checkoutSpecialOfferAcquisition,
      queryParameters: const {
        'special_offer_id': 'offer-1',
        'acquisition_intent_id': 'intent-1',
        'acquisition_intent_token': 'token-1',
      },
    ).toString();
    final anonymousRouter = await _pumpHarness(
      tester,
      unauthenticated,
      initialLocation: target,
    );
    await tester.pumpAndSettle();
    expect(anonymousRouter.routeInformationProvider.value.uri.path, RoutePath.login);
    final incompleteOnboarding = RouteSessionSnapshot(
      isEntryStateLoading: false,
      entryState: EntryState.fromJson({
        ...paymentNeeded.entryState!.toJson(),
        'onboarding_state': EntryOnboardingState.incomplete,
        'onboarding_completed': false,
        'needs_onboarding': true,
        'pending_invitation_count': 1,
      }),
    );
    final router = await _pumpHarness(
      tester,
      incompleteOnboarding,
      initialLocation: target,
    );
    await tester.pumpAndSettle();
    expect(router.routeInformationProvider.value.uri.toString(), target);
    router.go(RoutePath.specialOfferWithId('offer-1'));
    await tester.pumpAndSettle();
    expect(router.routeInformationProvider.value.uri.path, '/offers/offer-1');
    router.go(RoutePath.home);
    await tester.pumpAndSettle();
    expect(router.routeInformationProvider.value.uri.path, isNot(RoutePath.home));
  });

  testWidgets('package order results survive membership and onboarding gates', (
    tester,
  ) async {
    final incomplete = RouteSessionSnapshot(
      isEntryStateLoading: false,
      entryState: EntryState.fromJson({
        ...paymentNeeded.entryState!.toJson(),
        'onboarding_state': EntryOnboardingState.incomplete,
        'onboarding_completed': false,
        'needs_onboarding': true,
        'pending_invitation_count': 1,
        'needs_tier_election': true,
      }),
    );
    for (final session in [completedEntry, incomplete]) {
      for (final path in [
        RoutePath.checkoutReturn,
        RoutePath.checkoutSuccess,
        RoutePath.checkoutHostedCancel,
        RoutePath.checkoutCancel,
      ]) {
        final target = Uri(
          path: path,
          queryParameters: const {'special_offer_order_id': 'order-1'},
        ).toString();
        final router = await _pumpHarness(
          tester,
          session,
          initialLocation: Uri(
            path: RoutePath.boot,
            queryParameters: {'redirect': target},
          ).toString(),
        );
        await tester.pumpAndSettle();
        expect(router.routeInformationProvider.value.uri.toString(), target);
      }
    }
    final anonymous = await _pumpHarness(
      tester,
      unauthenticated,
      initialLocation: '${RoutePath.checkoutReturn}?special_offer_order_id=order-1',
    );
    await tester.pumpAndSettle();
    expect(anonymous.routeInformationProvider.value.uri.path, RoutePath.login);
  });

  testWidgets('An active free member can reach upgrade checkout', (tester) async {
    const free = RouteSessionSnapshot(
      isEntryStateLoading: false,
      entryState: EntryState(
        canEnterApp: true, onboardingState: EntryOnboardingState.completed,
        onboardingCompleted: true, membershipActive: true,
        needsOnboarding: false, needsPayment: false, role: 'learner',
        membership: EntryMembership(
          isActive: true, lifecycleState: EntryMembershipLifecycleState.active,
          source: 'free', canPurchase: true,
        ),
      ),
    );
    final router = await _pumpHarness(
      tester, free, initialLocation: RoutePath.checkoutMembership,
    );
    await tester.pump();
    await tester.pump();
    expect(router.routeInformationProvider.value.uri.path, RoutePath.checkoutMembership);
  });

  const ordinaryPaymentAndOnboardingNeeded = RouteSessionSnapshot(
    entryState: EntryState(
      canEnterApp: false,
      onboardingState: EntryOnboardingState.incomplete,
      onboardingCompleted: false,
      membershipActive: false,
      needsOnboarding: true,
      needsPayment: true,
      role: 'learner',
    ),
    isEntryStateLoading: false,
  );

  testWidgets('Tier selection precedes payment when requested by the server', (tester) async {
    final session = RouteSessionSnapshot(
      isEntryStateLoading: false,
      entryState: EntryState.fromJson({
        ...paymentNeeded.entryState!.toJson(), 'needs_tier_election': true,
      }),
    );
    final router = await _pumpHarness(tester, session,
      initialLocation: RoutePath.checkoutMembership);
    await tester.pump();
    expect(router.routeInformationProvider.value.uri.path, RoutePath.tierElection);
  });

  const welcomeAndPaymentNeeded = RouteSessionSnapshot(
    entryState: EntryState(
      canEnterApp: false,
      onboardingState: EntryOnboardingState.welcomePending,
      onboardingCompleted: false,
      membershipActive: false,
      needsOnboarding: true,
      needsPayment: true,
      role: 'learner',
    ),
    isEntryStateLoading: false,
  );

  const onboardingNeeded = RouteSessionSnapshot(
    entryState: EntryState(
      canEnterApp: false,
      onboardingState: EntryOnboardingState.incomplete,
      onboardingCompleted: false,
      membershipActive: true,
      needsOnboarding: true,
      needsPayment: false,
      role: 'learner',
    ),
    isEntryStateLoading: false,
  );

  const freeLearnerSignupOnboardingNeeded = RouteSessionSnapshot(
    entryState: EntryState(
      canEnterApp: false,
      onboardingState: EntryOnboardingState.incomplete,
      onboardingCompleted: false,
      membershipActive: true,
      needsOnboarding: true,
      needsPayment: false,
      role: 'learner',
      membership: EntryMembership(
        isActive: true,
        lifecycleState: EntryMembershipLifecycleState.active,
        futureBillingState: EntryMembershipFutureBillingState.none,
        status: 'active',
        source: 'free_learner_app_entry_access',
      ),
    ),
    isEntryStateLoading: false,
  );

  const welcomePending = RouteSessionSnapshot(
    entryState: EntryState(
      canEnterApp: false,
      onboardingState: EntryOnboardingState.welcomePending,
      onboardingCompleted: false,
      membershipActive: true,
      needsOnboarding: true,
      needsPayment: false,
      role: 'learner',
    ),
    isEntryStateLoading: false,
  );

  const tentativeSession = RouteSessionSnapshot(
    entryState: null,
    isEntryStateLoading: true,
  );

  final preEntryLegalSessions = <String, RouteSessionSnapshot>{
    'payment-needed': paymentNeeded,
    'onboarding-needed': onboardingNeeded,
    'welcome-pending': welcomePending,
  };

  test('production router matches the exact attempt route and identity', () {
    final container = ProviderContainer(
      overrides: [
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'https://example.test',
            subscriptionsEnabled: true,
          ),
        ),
        routeSessionSnapshotProvider.overrideWithValue(completedEntry),
      ],
    );
    addTearDown(container.dispose);
    final router = container.read(appRouterProvider);
    const id = '73c15b75-e666-5574-9bc1-9f8b86a6212c';
    final path = RoutePath.assessmentAttemptWithId(id);
    final match = router.configuration.findMatch(Uri.parse(path));
    expect(match.isError, isFalse);
    expect(match.pathParameters, {'id': id});
    final route = router.configuration.routes.whereType<GoRoute>().singleWhere(
      (route) => route.name == AppRoute.assessmentAttempt,
    );
    expect(route.path, RoutePath.assessmentAttempt);
    expect(route.builder, isNotNull);
    expect(route.redirect, isNull);
    expect(
      router.namedLocation(
        AppRoute.assessmentAttempt,
        pathParameters: {'id': id},
      ),
      path,
    );
  });

  testWidgets('anonymous attempt link keeps its target through login', (
    tester,
  ) async {
    const target = '/assessments/attempts/attempt-1?course=foreign';
    final router = await _pumpHarness(
      tester,
      unauthenticated,
      initialLocation: target,
    );
    await tester.pump();
    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, RoutePath.login);
    expect(uri.queryParameters['redirect'], target);
    expect(find.text('attempt-target:attempt-1'), findsNothing);
  });

  testWidgets('cold attempt link survives boot without becoming a new start', (
    tester,
  ) async {
    const target = '/assessments/attempts/attempt-1';
    final loading = await _pumpHarness(
      tester,
      entryLoading,
      initialLocation: target,
    );
    await tester.pump();
    final parked = loading.routeInformationProvider.value.uri;
    expect(parked.path, RoutePath.boot);
    expect(parked.queryParameters['redirect'], target);
    final ready = await _pumpHarness(
      tester,
      completedEntry,
      initialLocation: parked.toString(),
    );
    await tester.pump();
    await tester.pump();
    expect(ready.routeInformationProvider.value.uri.path, target);
    expect(find.text('attempt-target:attempt-1'), findsOneWidget);
    expect(
      ready.routeInformationProvider.value.uri.path,
      isNot('/assessment/attempt-1'),
    );
  });

  for (final entry in preEntryLegalSessions.entries) {
    testWidgets('attempt link preserves ${entry.key} app-entry requirement', (
      tester,
    ) async {
      final router = await _pumpHarness(
        tester,
        entry.value,
        initialLocation: '/assessments/attempts/attempt-1',
      );
      await tester.pump();
      expect(
        router.routeInformationProvider.value.uri.path,
        entryStateRouteTarget(entry.value.entryState!),
      );
      expect(find.text('attempt-target:attempt-1'), findsNothing);
    });
  }

  test('app router synchronizes initial home ambient media policy', () {
    final container = ProviderContainer(
      overrides: [
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'https://example.test',
            subscriptionsEnabled: true,
          ),
        ),
        routeSessionSnapshotProvider.overrideWithValue(completedEntry),
        ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
      ],
    );
    addTearDown(container.dispose);

    final router = container.read(appRouterProvider);

    expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
    final runtime = container.read(ambientMediaRuntimeStateProvider);
    expect(
      runtime.routePolicy.policyClass,
      RouteMediaPolicyClass.learnerPreserveRender,
    );
    expect(runtime.canRender, isTrue);
  });

  test('app router emits V2 boot-hold resolution for initial boot route', () {
    BootLog.resetForTesting();
    final container = ProviderContainer(
      overrides: [
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'https://example.test',
            subscriptionsEnabled: true,
          ),
        ),
        routeSessionSnapshotProvider.overrideWithValue(tentativeSession),
      ],
    );
    addTearDown(container.dispose);

    final router = container.read(appRouterProvider);

    expect(router.routeInformationProvider.value.uri.path, RoutePath.boot);
    final events = BootLog.eventsSnapshot();
    _requiredBootEvent(events, 'boot.route_resolution_start');
    _requiredBootEvent(events, 'boot.route_resolution_complete');
    final start = _requiredBootEvent(
      events,
      'boot.router.boot_hold_resolution_start',
    );
    final complete = _requiredBootEvent(
      events,
      'boot.router.boot_hold_resolution_complete',
    );
    final startData = _eventData(start);
    final completeData = _eventData(complete);

    expect(startData['resolution_kind'], 'boot_hold');
    expect(startData['entry_state_status'], 'loading');
    expect(startData['has_entry_state'], isFalse);
    expect(startData['can_enter_app'], isFalse);
    expect(startData['input_route_path'], RoutePath.boot);
    expect(startData['selected_route_path'], RoutePath.boot);
    expect(startData['route_class'], 'public');
    expect(startData['route_decision'], 'boot_hold');
    expect(startData['elapsed_ms'], isA<num>());
    expect(completeData['resolution_kind'], 'boot_hold');
    expect(completeData['selected_route_path'], RoutePath.boot);
    expect(completeData['elapsed_ms'], isA<num>());
  });

  test(
    'app router emits protected Home V2 after entry-state completion marker',
    () {
      BootLog.resetForTesting();
      BootLog.event(
        'boot.entry_state_request_complete',
        const <String, Object?>{
          'endpoint_id': 'entry_state',
          'path': '/entry-state',
          'status': 'success',
          'status_class': '2xx',
          'backend_request_id': 'request-test',
          'can_enter_app': true,
          'outcome': 'complete',
        },
        phase: BootPhase.securityBootstrap,
        owner: 'entry_state_repository',
        outcome: 'complete',
      );
      final container = ProviderContainer(
        overrides: [
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'https://example.test',
              subscriptionsEnabled: true,
            ),
          ),
          routeSessionSnapshotProvider.overrideWithValue(completedEntry),
        ],
      );
      addTearDown(container.dispose);

      final router = container.read(appRouterProvider);

      expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
      final events = BootLog.eventsSnapshot();
      final start = _requiredBootEvent(
        events,
        'boot.router.protected_home_resolution_start',
      );
      final complete = _requiredBootEvent(
        events,
        'boot.router.protected_home_resolution_complete',
      );
      final startData = _eventData(start);
      final completeData = _eventData(complete);

      expect(startData['resolution_kind'], 'protected_home');
      expect(startData['entry_state_status'], 'can_enter_app');
      expect(startData['has_entry_state'], isTrue);
      expect(startData['can_enter_app'], isTrue);
      expect(startData['input_route_path'], RoutePath.home);
      expect(startData['selected_route_path'], RoutePath.home);
      expect(startData['route_class'], 'authenticated');
      expect(startData['route_decision'], 'home');
      expect(startData['elapsed_ms'], isA<num>());
      expect(completeData['resolution_kind'], 'protected_home');
      expect(completeData['selected_route_path'], RoutePath.home);
      expect(completeData['elapsed_ms'], isA<num>());
      expect(
        _eventSequence(events, 'boot.entry_state_request_complete'),
        lessThan(
          _eventSequence(events, 'boot.router.protected_home_resolution_start'),
        ),
      );
      expect(
        _eventSequence(events, 'boot.router.protected_home_resolution_start'),
        lessThan(
          _eventSequence(
            events,
            'boot.router.protected_home_resolution_complete',
          ),
        ),
      );
    },
  );

  test(
    'app router keeps initial pre-entry ambient media policy non-rendering',
    () {
      final container = ProviderContainer(
        overrides: [
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'https://example.test',
              subscriptionsEnabled: true,
            ),
          ),
          routeSessionSnapshotProvider.overrideWithValue(paymentNeeded),
          ambientMediaRuntimeAuthGateProvider.overrideWithValue(false),
        ],
      );
      addTearDown(container.dispose);

      final router = container.read(appRouterProvider);

      expect(
        router.routeInformationProvider.value.uri.path,
        isNot(RoutePath.home),
      );
      final runtime = container.read(ambientMediaRuntimeStateProvider);
      expect(
        runtime.routePolicy.policyClass,
        isNot(RouteMediaPolicyClass.learnerPreserveRender),
      );
      expect(runtime.shouldDispose, isTrue);
      expect(runtime.canRender, isFalse);
    },
  );

  for (final (label, session, expectLogin) in [
    ('gäst', unauthenticated, true), ('medlem', completedEntry, false),
  ]) {
    testWidgets('The session booking action retains the calendar for $label', (tester) async {
      const target = '/booking?vy=bolag&erbjudande=exempel&start=2027-01-03T12%3A00%3A00Z';
      final router = await _pumpHarness(tester, session, initialLocation: target);
      await tester.pump();
      final location = router.routeInformationProvider.value.uri;
      if (expectLogin) {
        expect(location.path, RoutePath.login);
        expect(Uri.parse(location.queryParameters['redirect']!), Uri.parse(target));
      } else {
        expect(location, Uri.parse(target));
        expect(find.byKey(const ValueKey('booking')), findsOneWidget);
      }
    });
  }

  testWidgets('A signed-in account without membership can open the company booking calendar', (tester) async {
    const entry = EntryState(canEnterApp: false, onboardingState: 'incomplete', onboardingCompleted: false,
      membershipActive: false, needsOnboarding: true, needsPayment: true, role: 'learner');
    final router = await _pumpHarness(tester, const RouteSessionSnapshot(entryState: entry, isEntryStateLoading: false),
        initialLocation: '/booking?vy=bolag');
    await tester.pump();
    expect(router.routeInformationProvider.value.uri.toString(), '/booking?vy=bolag');
    expect(find.byKey(const ValueKey('booking')), findsOneWidget);
  });

  for (final initialLocation in [
    RoutePath.login,
    RoutePath.signup,
    RoutePath.home,
    RoutePath.checkoutMembership,
    RoutePath.createProfile,
  ]) {
    testWidgets(
      'backend pending invitation precedes checkout from $initialLocation',
      (tester) async {
        const entry = EntryState(
          canEnterApp: false,
          onboardingState: 'incomplete',
          onboardingCompleted: false,
          membershipActive: false,
          needsOnboarding: true,
          needsPayment: true,
          role: 'learner',
          pendingInvitationCount: 1,
        );
        final router = await _pumpHarness(
          tester,
          const RouteSessionSnapshot(
            entryState: entry,
            isEntryStateLoading: false,
          ),
          initialLocation: initialLocation,
        );
        await tester.pump();
        expect(
          router.routeInformationProvider.value.uri.path,
          RoutePath.invitations,
        );
        expect(entry.canEnterApp, isFalse);
        expect(entry.needsPayment, isTrue);
        expect(entryStateRouteTarget(entry), RoutePath.invitations);
      },
    );
  }

  for (final membershipPath in [
    RoutePath.profileSubscription,
    RoutePath.checkoutMembership,
  ]) {
    testWidgets('explicit invitation choice allows only $membershipPath', (
      tester,
    ) async {
      const entry = EntryState(
        canEnterApp: false,
        onboardingState: 'incomplete',
        onboardingCompleted: false,
        membershipActive: false,
        needsOnboarding: true,
        needsPayment: true,
        pendingInvitationCount: 1,
        role: 'learner',
      );
      final router = await _pumpHarness(
        tester,
        const RouteSessionSnapshot(
          entryState: entry,
          isEntryStateLoading: false,
        ),
        initialLocation: RoutePath.signup,
      );
      await tester.pump();
      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.invitations,
      );
      router.go(RoutePath.withInvitationMembershipChoice(membershipPath));
      await tester.pump();
      expect(router.routeInformationProvider.value.uri.path, membershipPath);
      expect(entryStateRouteTarget(entry), RoutePath.invitations);
      expect(entry.canEnterApp, isFalse);
      expect(entry.needsPayment, isTrue);
      router.go(RoutePath.login);
      await tester.pump();
      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.invitations,
      );
    });
  }

  for (final location in [
    '${RoutePath.home}?invitation_choice=membership',
    '${RoutePath.profileSubscription}?invitation_choice=anything',
    '${RoutePath.profileSubscription}?invitation_choice=membership&invitation_choice=membership',
  ]) {
    testWidgets('invitation choice cannot bypass entry through $location', (
      tester,
    ) async {
      const entry = EntryState(
        canEnterApp: false,
        onboardingState: 'completed',
        onboardingCompleted: true,
        membershipActive: false,
        needsOnboarding: false,
        needsPayment: true,
        pendingInvitationCount: 1,
        role: 'learner',
      );
      final router = await _pumpHarness(
        tester,
        const RouteSessionSnapshot(
          entryState: entry,
          isEntryStateLoading: false,
        ),
        initialLocation: location,
      );
      await tester.pump();
      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.invitations,
      );
      expect(entry.canEnterApp, isFalse);
    });
  }

  group('native lesson links', () {
    const lesson = 'd4891c6c-d3d6-5063-8637-4fa622af4e63';
    const room = '89b67954-e304-53c0-8b89-138ae3d2027b';
    for (final path in [
      '/invitations?live_lesson=$lesson',
      '/classrooms/$room?live_lesson=$lesson',
    ]) {
      for (final link in [
        'https://app.example.invalid/#$path',
        'https://app.example.invalid$path',
        'avelilesson://open$path',
      ]) {
        test('cold launch keeps the target from $link', () {
          expect(resolveInitialIssuedLinkLocation(
            isWeb: false, platformRouteName: link, baseUri: Uri(),
          ), path);
        });
        testWidgets('warm launch preserves $link through login', (tester) async {
          final router = await _pumpHarness(tester, unauthenticated);
          await router.routeInformationProvider.didPushRouteInformation(
            RouteInformation(uri: Uri.parse(link)),
          );
          await tester.pump();
          final uri = router.routerDelegate.currentConfiguration.uri;
          expect(uri.path, RoutePath.login);
          expect(uri.queryParameters['redirect'], path);
          await tester.pumpWidget(const SizedBox.shrink());
        });
      }
    }

    test('rejects unrelated OS links and ambiguous lesson addresses', () {
      for (final address in [
        'https://other.example/#/invitations?live_lesson=$lesson',
        'https://app.example.invalid/profile#/invitations?live_lesson=$lesson',
        'https://app.example.invalid/#//other.example/invitations?live_lesson=$lesson',
        'avelilesson://open/invitations?live_lesson=$lesson&live_lesson=$room',
        'avelilesson://open/classrooms/invalid?live_lesson=$lesson',
      ]) {
        expect(nativeLessonInvitationLocation(Uri.parse(address)), isNull);
      }
    });
  });

  testWidgets('a previously sent invitation mounts the ordinary classroom with its lesson context', (tester) async {
    const room = '89b67954-e304-53c0-8b89-138ae3d2027b';
    const lesson = 'd4891c6c-d3d6-5063-8637-4fa622af4e63';
    final pending = Completer<ClassroomEntryViewPayload>();
    var reads = 0;
    final container = ProviderContainer(overrides: [
      appConfigProvider.overrideWithValue(const AppConfig(apiBaseUrl: 'https://example.test', subscriptionsEnabled: true)),
      routeSessionSnapshotProvider.overrideWithValue(paymentNeeded),
      liveClassroomJoinFunnelSinkProvider.overrideWithValue(const InertLiveClassroomJoinFunnelSink()),
      invitedLessonsProvider.overrideWith((ref) async => ++reads == 1 ? [] : [InvitedLesson(lesson, 'Live', DateTime(2026), room)]),
      classroomEntryViewProvider(room).overrideWith((ref) => pending.future),
    ]);
    addTearDown(container.dispose);
    final router = container.read(appRouterProvider);
    final homeList = container.listen(invitedLessonsProvider, (_, _) {});
    addTearDown(homeList.close);
    await container.read(invitedLessonsProvider.future);
    router.go('/invitations?live_lesson=$lesson');
    await tester.pumpWidget(UncontrolledProviderScope(container: container, child: const _RouterHarness()));
    for (var i = 0; i < 8; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    expect(find.byType(ClassroomPage), findsOneWidget);
    expect(router.routerDelegate.currentConfiguration.uri.toString(), '/classrooms/$room?live_lesson=$lesson');
    expect(container.read(classroomInvitationProvider), (classroomId: room, lessonId: lesson));
    await tester.pumpWidget(const SizedBox.shrink());
  });

  for (final target in [
    '/invitations?live_lesson=d4891c6c-d3d6-5063-8637-4fa622af4e63',
    '/classrooms/89b67954-e304-53c0-8b89-138ae3d2027b?live_lesson=d4891c6c-d3d6-5063-8637-4fa622af4e63',
  ]) {
  testWidgets('live invitation survives login without membership: $target', (tester) async {
    expect(resolveInitialIssuedLinkLocation(isWeb: true, platformRouteName: '/', baseUri: Uri.parse('https://app.example.invalid/#$target')), target);
    const entry = EntryState(
      canEnterApp: false, onboardingState: 'incomplete', onboardingCompleted: false,
      membershipActive: false, needsOnboarding: true, needsPayment: true, role: 'learner',
    );
    final router = await _pumpHarness(tester,
      const RouteSessionSnapshot(entryState: entry, isEntryStateLoading: false),
      initialLocation: Uri(path: RoutePath.login, queryParameters: {'redirect': target}).toString(),
    );
    await tester.pumpAndSettle();
    expect(router.routeInformationProvider.value.uri.toString(), target);
  });
  }

  testWidgets('pending invitation does not block an active member', (
    tester,
  ) async {
    const entry = EntryState(
      canEnterApp: true,
      onboardingState: 'completed',
      onboardingCompleted: true,
      membershipActive: true,
      needsOnboarding: false,
      needsPayment: false,
      role: 'learner',
      pendingInvitationCount: 1,
    );
    final router = await _pumpHarness(
      tester,
      const RouteSessionSnapshot(entryState: entry, isEntryStateLoading: false),
      initialLocation: RoutePath.home,
    );
    await tester.pump();
    expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
    expect(entryStateRouteTarget(entry), RoutePath.home);
    router.go(RoutePath.invitations);
    await tester.pump();
    expect(
      router.routeInformationProvider.value.uri.path,
      RoutePath.invitations,
    );
  });

  testWidgets('pending invitation preserves a password reset route', (
    tester,
  ) async {
    const entry = EntryState(
      canEnterApp: false,
      onboardingState: 'incomplete',
      onboardingCompleted: false,
      membershipActive: false,
      needsOnboarding: true,
      needsPayment: true,
      role: 'learner',
      pendingInvitationCount: 1,
    );
    final router = await _pumpHarness(
      tester,
      const RouteSessionSnapshot(entryState: entry, isEntryStateLoading: false),
      initialLocation: '/reset-password?token=reset-fixture',
    );
    await tester.pump();
    expect(
      router.routeInformationProvider.value.uri.path,
      RoutePath.resetPassword,
    );
  });

  testWidgets(
    'accepting an invitation keeps its page while entry state refreshes',
    (tester) async {
      const entry = EntryState(
        canEnterApp: false,
        onboardingState: 'incomplete',
        onboardingCompleted: false,
        membershipActive: false,
        needsOnboarding: true,
        needsPayment: true,
        role: 'learner',
        pendingInvitationCount: 1,
      );
      final router = await _pumpHarness(
        tester,
        const RouteSessionSnapshot(
          entryState: entry,
          isEntryStateLoading: true,
        ),
        initialLocation: RoutePath.invitations,
      );
      await tester.pump();
      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.invitations,
      );
    },
  );

  test(
    'entry state validates the optional backend pending invitation count',
    () {
      final base = <String, dynamic>{
        'can_enter_app': false,
        'onboarding_state': 'incomplete',
        'onboarding_completed': false,
        'membership_active': false,
        'needs_onboarding': true,
        'needs_payment': true,
        'role': 'learner',
      };
      expect(EntryState.fromJson(base).pendingInvitationCount, 0);
      expect(
        EntryState.fromJson({
          ...base,
          'pending_invitation_count': 2,
        }).pendingInvitationCount,
        2,
      );
      for (final invalid in [-1, true, '2', 1.5]) {
        expect(
          () => EntryState.fromJson({
            ...base,
            'pending_invitation_count': invalid,
          }),
          throwsFormatException,
        );
      }
    },
  );

  test('entry state model accepts only canonical onboarding states', () {
    final state = EntryState.fromJson({
      'can_enter_app': false,
      'onboarding_state': EntryOnboardingState.welcomePending,
      'onboarding_completed': false,
      'membership_active': true,
      'needs_onboarding': true,
      'needs_payment': false,
      'role': 'learner',
    });

    expect(state.onboardingState, EntryOnboardingState.welcomePending);
    expect(
      () => EntryState.fromJson({
        'can_enter_app': false,
        'onboarding_state': 'profile_created',
        'onboarding_completed': false,
        'membership_active': true,
        'needs_onboarding': true,
        'needs_payment': false,
        'role': 'learner',
      }),
      throwsFormatException,
    );
  });

  test('entry membership parses nullable cancellation timestamps', () {
    final state = EntryState.fromJson({
      'can_enter_app': true,
      'onboarding_state': EntryOnboardingState.completed,
      'onboarding_completed': true,
      'membership_active': true,
      'needs_onboarding': false,
      'needs_payment': false,
      'role': 'learner',
      'membership': {
        'is_active': true,
        'lifecycle_state':
            EntryMembershipLifecycleState.canceledActiveUntilExpiry,
        'future_billing_state': EntryMembershipFutureBillingState.noMoreBilling,
        'status': 'canceled',
        'source': 'purchase',
        'expires_at': '2099-06-01T00:00:00Z',
        'access_ends_at': '2099-06-01T00:00:00Z',
        'last_renewed_at': '2099-04-01T00:00:00Z',
        'canceled_at': '2099-05-01T00:00:00Z',
        'cancel_request_state':
            EntryMembershipCancelRequestState.pendingProviderConfirmation,
        'cancel_requested_at': '2099-05-01T00:00:00Z',
        'cancel_effective_at': '2099-06-01T00:00:00Z',
        'provider': 'stripe',
        'provider_subscription_id': 'sub_canceled',
        'can_reactivate': true,
      },
    });

    expect(state.membership?.expiresAt, DateTime.utc(2099, 6, 1));
    expect(state.membership?.lastRenewedAt, DateTime.utc(2099, 4, 1));
    expect(state.membership?.canceledAt, DateTime.utc(2099, 5, 1));
    expect(
      state.membership?.lifecycleState,
      EntryMembershipLifecycleState.canceledActiveUntilExpiry,
    );
    expect(
      state.membership?.toJson()['expires_at'],
      '2099-06-01T00:00:00.000Z',
    );
    expect(
      state.membership?.toJson()['last_renewed_at'],
      '2099-04-01T00:00:00.000Z',
    );
    expect(
      state.membership?.futureBillingState,
      EntryMembershipFutureBillingState.noMoreBilling,
    );
    expect(state.membership?.accessEndsAt, DateTime.utc(2099, 6, 1));
    expect(
      state.membership?.cancelRequestState,
      EntryMembershipCancelRequestState.pendingProviderConfirmation,
    );
    expect(state.membership?.cancelRequestedAt, DateTime.utc(2099, 5, 1));
    expect(state.membership?.cancelEffectiveAt, DateTime.utc(2099, 6, 1));
    expect(state.membership?.canReactivate, isTrue);
    expect(state.membership?.toJson()['can_reactivate'], isTrue);
  });

  testWidgets('unauthenticated users redirect private routes to login', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, unauthenticated);

    router.go(RoutePath.home);
    await tester.pump();

    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, RoutePath.login);
    expect(uri.queryParameters['redirect'], RoutePath.home);
  });

  testWidgets('invite route remains public without entry state', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, unauthenticated);
    final invitePath = RoutePath.inviteWithToken('token-123');

    router.go(invitePath);
    await tester.pump();

    expect(router.routeInformationProvider.value.uri.path, invitePath);
  });

  testWidgets('legacy invite link canonicalizes once to invite route', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, onboardingNeeded);
    final invitePath = RoutePath.inviteWithToken('INV123');

    router.go('${RoutePath.createProfile}?invitation_code=INV123');
    await tester.pump();

    expect(router.routeInformationProvider.value.uri.path, invitePath);
    expect(router.routeInformationProvider.value.uri.queryParameters, isEmpty);

    await tester.pump();
    expect(router.routeInformationProvider.value.uri.path, invitePath);
  });

  test('legacy invite visible URL normalizes to canonical hash route', () {
    final invitePath = RoutePath.inviteWithToken('INV123');
    final visibleLocation = canonicalHashRouteLocation(invitePath);
    final visibleUri = Uri.parse('https://app.example.invalid$visibleLocation');

    expect(visibleLocation, '/#/invite/INV123');
    expect(visibleUri.path, '/');
    expect(visibleUri.fragment, invitePath);
    expect(visibleLocation, isNot(contains(RoutePath.createProfile)));
    expect(visibleLocation, isNot(contains('invitation_code')));
  });

  test('direct invite hash URL keeps canonical invite route as fragment', () {
    final invitePath = RoutePath.inviteWithToken('direct-token');
    final uri = Uri.parse(
      'https://app.example.invalid${canonicalHashRouteLocation(invitePath)}',
    );

    expect(uri.path, '/');
    expect(uri.queryParameters, isEmpty);
    expect(uri.fragment, invitePath);
  });

  testWidgets('invite route bypasses boot redirect while entry state loads', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, tentativeSession);
    final invitePath = RoutePath.inviteWithToken('loading-token');

    router.go(invitePath);
    await tester.pump();

    expect(router.routeInformationProvider.value.uri.path, invitePath);
  });

  testWidgets(
    'reset-password route bypasses boot redirect while entry state loads',
    (tester) async {
      final router = await _pumpHarness(tester, tentativeSession);

      router.go('${RoutePath.resetPassword}?token=loading-reset-token');
      await tester.pump();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, RoutePath.resetPassword);
      expect(uri.queryParameters['token'], 'loading-reset-token');
      expect(uri.path, isNot(RoutePath.boot));
      expect(uri.toString(), isNot(contains('/boot?redirect=')));
    },
  );

  testWidgets(
    'special offer route bypasses boot redirect while entry state loads',
    (tester) async {
      final router = await _pumpHarness(tester, tentativeSession);
      final offerPath = RoutePath.specialOfferWithId('offer-1');

      router.go('$offerPath?offer_link=opaque');
      await tester.pumpAndSettle();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, offerPath);
      expect(uri.queryParameters['offer_link'], 'opaque');
      expect(uri.path, isNot(RoutePath.boot));
      expect(uri.path, isNot(RoutePath.login));
      expect(uri.toString(), isNot(contains('/boot?redirect=')));
      expect(find.byKey(const ValueKey('special-offer')), findsOneWidget);
    },
  );

  testWidgets(
    'cold-start special offer initial location remains public while loading',
    (tester) async {
      final offerPath = RoutePath.specialOfferWithId('offer-1');
      final router = await _pumpHarness(
        tester,
        tentativeSession,
        initialLocation: '$offerPath?offer_link=opaque',
      );
      await tester.pumpAndSettle();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, offerPath);
      expect(uri.queryParameters['offer_link'], 'opaque');
      expect(uri.path, isNot(RoutePath.boot));
      expect(uri.path, isNot(RoutePath.login));
      expect(uri.toString(), isNot(contains('/boot?redirect=')));
      expect(find.byKey(const ValueKey('special-offer')), findsOneWidget);
    },
  );

  testWidgets(
    'unauthenticated reset-password route does not redirect to login',
    (tester) async {
      final router = await _pumpHarness(tester, unauthenticated);

      router.go('${RoutePath.resetPassword}?token=public-reset-token');
      await tester.pump();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, RoutePath.resetPassword);
      expect(uri.queryParameters['token'], 'public-reset-token');
      expect(uri.path, isNot(RoutePath.login));
      expect(uri.toString(), isNot(contains('/login?redirect=')));
    },
  );

  testWidgets(
    'cold-start unauthenticated special offer initial location remains public',
    (tester) async {
      final offerPath = RoutePath.specialOfferWithId('offer-1');
      final router = await _pumpHarness(
        tester,
        unauthenticated,
        initialLocation: '$offerPath?offer_link=opaque',
      );
      await tester.pumpAndSettle();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, offerPath);
      expect(uri.queryParameters['offer_link'], 'opaque');
      expect(uri.path, isNot(RoutePath.boot));
      expect(uri.path, isNot(RoutePath.login));
      expect(find.byKey(const ValueKey('special-offer')), findsOneWidget);
    },
  );

  testWidgets(
    'unauthenticated special offer route remains public without entry state',
    (tester) async {
      final router = await _pumpHarness(tester, unauthenticated);
      final offerPath = RoutePath.specialOfferWithId('offer-1');

      router.go('$offerPath?offer_link=opaque');
      await tester.pumpAndSettle();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, offerPath);
      expect(uri.queryParameters['offer_link'], 'opaque');
      expect(uri.path, isNot(RoutePath.boot));
      expect(uri.path, isNot(RoutePath.login));
      expect(find.byKey(const ValueKey('special-offer')), findsOneWidget);
    },
  );

  testWidgets(
    'teacher profile route bypasses boot redirect while entry state loads',
    (tester) async {
      final router = await _pumpHarness(tester, tentativeSession);
      final teacherPath = RoutePath.teacherProfileWithId('teacher-1');

      router.go(teacherPath);
      await tester.pumpAndSettle();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, teacherPath);
      expect(uri.path, isNot(RoutePath.boot));
      expect(uri.path, isNot(RoutePath.login));
      expect(uri.toString(), isNot(contains('/boot?redirect=')));
      expect(find.byKey(const ValueKey('teacher-profile')), findsOneWidget);
    },
  );

  testWidgets(
    'cold-start unauthenticated teacher profile location remains public',
    (tester) async {
      final teacherPath = RoutePath.teacherProfileWithId('teacher-1');
      final router = await _pumpHarness(
        tester,
        unauthenticated,
        initialLocation: teacherPath,
      );
      await tester.pumpAndSettle();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, teacherPath);
      expect(uri.path, isNot(RoutePath.boot));
      expect(uri.path, isNot(RoutePath.login));
      expect(find.byKey(const ValueKey('teacher-profile')), findsOneWidget);
    },
  );

  testWidgets(
    'unauthenticated teacher profile route remains public without entry state',
    (tester) async {
      final router = await _pumpHarness(tester, unauthenticated);
      final teacherPath = RoutePath.teacherProfileWithId('teacher-1');

      router.go(teacherPath);
      await tester.pumpAndSettle();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, teacherPath);
      expect(uri.path, isNot(RoutePath.boot));
      expect(uri.path, isNot(RoutePath.login));
      expect(find.byKey(const ValueKey('teacher-profile')), findsOneWidget);
    },
  );

  for (final entry in {
    'loading': tentativeSession,
    'anonymous': unauthenticated,
    'payment-needed': paymentNeeded,
    'onboarding-needed': onboardingNeeded,
  }.entries) {
    testWidgets('credential verification stays public for ${entry.key}', (tester) async {
      const location = '/diplom/AV-2026-TEST?source=shared';
      final router = await _pumpHarness(tester, entry.value, initialLocation: location);
      await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.toString(), location);
      expect(find.byKey(const ValueKey('credential-verify')), findsOneWidget);
      router.refresh();
      await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.toString(), location);
    });
  }

  for (final entry in {'loading': tentativeSession, 'anonymous': unauthenticated}.entries) {
    testWidgets('boot restores verification without login for ${entry.key}', (tester) async {
      const location = '/diplom/AV-2026-TEST';
      final router = await _pumpHarness(
        tester, entry.value,
        initialLocation: '${RoutePath.boot}?redirect=${Uri.encodeComponent(location)}',
      );
      await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.path, location);
      expect(find.byKey(const ValueKey('credential-verify')), findsOneWidget);
    });
  }

  testWidgets('payment-needed users can view the public teacher page', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, paymentNeeded);
    final teacherPath = RoutePath.teacherProfileWithId('teacher-1');

    router.go(teacherPath);
    await tester.pumpAndSettle();

    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, teacherPath);
    expect(uri.path, isNot(RoutePath.checkoutMembership));
    expect(find.byKey(const ValueKey('teacher-profile')), findsOneWidget);
  });

  testWidgets('onboarding-needed users can view the public teacher page', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, onboardingNeeded);
    final teacherPath = RoutePath.teacherProfileWithId('teacher-1');

    router.go(teacherPath);
    await tester.pumpAndSettle();

    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, teacherPath);
    expect(uri.path, isNot(RoutePath.createProfile));
    expect(find.byKey(const ValueKey('teacher-profile')), findsOneWidget);
  });

  testWidgets('reset-password route bypasses pre-entry redirects', (
    tester,
  ) async {
    final router = await _pumpHarness(
      tester,
      ordinaryPaymentAndOnboardingNeeded,
    );

    router.go('${RoutePath.resetPassword}?token=pre-entry-reset-token');
    await tester.pump();

    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, RoutePath.resetPassword);
    expect(uri.queryParameters['token'], 'pre-entry-reset-token');
    expect(uri.path, isNot(RoutePath.checkoutMembership));
    expect(uri.path, isNot(RoutePath.createProfile));
    expect(uri.path, isNot(RoutePath.login));
  });

  testWidgets(
    'payment-needed users can view special offer before acquisition checkout',
    (tester) async {
      final router = await _pumpHarness(tester, paymentNeeded);
      final offerPath = RoutePath.specialOfferWithId('offer-1');

      router.go('$offerPath?offer_link=opaque');
      await tester.pumpAndSettle();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, offerPath);
      expect(uri.queryParameters['offer_link'], 'opaque');
      expect(uri.path, isNot(RoutePath.checkoutMembership));
      expect(find.byKey(const ValueKey('special-offer')), findsOneWidget);
    },
  );

  testWidgets(
    'onboarding-needed users can view special offer before acquisition',
    (tester) async {
      final router = await _pumpHarness(tester, onboardingNeeded);
      final offerPath = RoutePath.specialOfferWithId('offer-1');

      router.go('$offerPath?offer_link=opaque');
      await tester.pumpAndSettle();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, offerPath);
      expect(uri.queryParameters['offer_link'], 'opaque');
      expect(uri.path, isNot(RoutePath.createProfile));
      expect(find.byKey(const ValueKey('special-offer')), findsOneWidget);
    },
  );

  testWidgets(
    'welcome-pending users can view special offer before acquisition',
    (tester) async {
      final router = await _pumpHarness(tester, welcomePending);
      final offerPath = RoutePath.specialOfferWithId('offer-1');

      router.go('$offerPath?offer_link=opaque');
      await tester.pumpAndSettle();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, offerPath);
      expect(uri.queryParameters['offer_link'], 'opaque');
      expect(uri.path, isNot(RoutePath.welcome));
      expect(find.byKey(const ValueKey('special-offer')), findsOneWidget);
    },
  );

  testWidgets('reset-password route passes token to NewPasswordPage', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, unauthenticated);

    router.go('${RoutePath.resetPassword}?token=page-token');
    await tester.pumpAndSettle();

    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, RoutePath.resetPassword);
    expect(uri.queryParameters['token'], 'page-token');
    expect(find.byType(_ResetPasswordTokenProbe), findsOneWidget);

    final probe = tester.widget<_ResetPasswordTokenProbe>(
      find.byType(_ResetPasswordTokenProbe),
    );
    expect(probe.page.token, 'page-token');
    expect(find.text('reset-token:page-token'), findsOneWidget);
  });

  testWidgets('invite route remains stable for payment-needed entry state', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, paymentNeeded);
    final invitePath = RoutePath.inviteWithToken('payment-token');

    router.go(invitePath);
    await tester.pump();

    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, invitePath);
    expect(uri.path, isNot(RoutePath.checkoutMembership));
  });

  testWidgets('invite route remains stable for onboarding-needed entry state', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, onboardingNeeded);
    final invitePath = RoutePath.inviteWithToken('onboarding-token');

    router.go(invitePath);
    await tester.pump();

    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, invitePath);
    expect(uri.path, isNot(RoutePath.createProfile));
  });

  testWidgets('invite route remains stable for completed entry state', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, completedEntry);
    final invitePath = RoutePath.inviteWithToken('complete-token');

    router.go(invitePath);
    await tester.pump();

    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, invitePath);
    expect(uri.path, isNot(RoutePath.home));
  });

  testWidgets('invite route bypasses pre-entry redirects', (tester) async {
    final router = await _pumpHarness(
      tester,
      ordinaryPaymentAndOnboardingNeeded,
    );
    final invitePath = RoutePath.inviteWithToken('pre-entry-token');

    router.go(invitePath);
    await tester.pump();

    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, invitePath);
    expect(uri.path, isNot(RoutePath.checkoutMembership));
    expect(uri.path, isNot(RoutePath.createProfile));
  });

  testWidgets('course signup retains its overview across refresh and entry', (
    tester,
  ) async {
    const course = '/course/course-preview';
    final session = StateProvider<RouteSessionSnapshot>((ref) => entryLoading);
    final router = await _pumpHarness(
      tester,
      entryLoading,
      initialLocation: course,
      changingSession: session,
    );
    await tester.pumpAndSettle();
    expect(router.state.uri.toString(), course);
    final scope = ProviderScope.containerOf(
      tester.element(find.byType(_RouterHarness)),
      listen: false,
    );
    scope.read(session.notifier).state = unauthenticated;
    await tester.pumpAndSettle();
    expect(router.state.uri.toString(), course);
    final login = Uri(
      path: RoutePath.login,
      queryParameters: authRedirectParameters(course),
    ).toString();
    router.push<void>(login);
    await tester.pumpAndSettle();
    expect(router.state.uri.path, RoutePath.login);
    scope.read(session.notifier).state = entryLoading;
    await tester.pumpAndSettle();
    expect(router.state.uri.path, RoutePath.login);
    scope.read(session.notifier).state = onboardingNeeded;
    await tester.pumpAndSettle();
    expect(router.state.uri.path, RoutePath.createProfile);
    expect(readAuthRedirect(router.state.uri), course);
    scope.read(session.notifier).state = completedEntry;
    await tester.pumpAndSettle();
    expect(router.state.uri.toString(), course);
    expect(tester.takeException(), isNull);
  });

  for (final choice in [MainMenuDestination.owned, MainMenuDestination.rooms]) {
    testWidgets(
      'pushed native menu login can cancel and resumes across loading (${choice.name})',
      (tester) async {
        final session = StateProvider<RouteSessionSnapshot>(
          (ref) => unauthenticated,
        );
        final router = await _pumpHarness(
          tester,
          unauthenticated,
          changingSession: session,
        );
        final origin = find.byKey(const ValueKey('menu-origin'));
        final scope = ProviderScope.containerOf(
          tester.element(origin),
          listen: false,
        );

        Future<void> openLogin() async {
          choice.open(tester.element(origin));
          await tester.pumpAndSettle();
          expect(
            router.routerDelegate.currentConfiguration.uri.path,
            RoutePath.landing,
          );
          expect(router.state.uri.path, RoutePath.login);
          expect(readAuthRedirect(router.state.uri), choice.location);
        }

        await openLogin();
        await tester.binding.handlePopRoute();
        await tester.pumpAndSettle();
        expect(origin, findsOneWidget);
        expect(router.state.uri.path, RoutePath.landing);
        await openLogin();

        scope.read(session.notifier).state = entryLoading;
        await tester.pumpAndSettle();
        expect(router.state.uri.path, RoutePath.login);
        scope.read(session.notifier).state = completedEntry;
        await tester.pumpAndSettle();
        expect(router.state.uri.toString(), choice.location);
        expect(tester.takeException(), isNull);
      },
      skip: kIsWeb,
    );
  }

  for (final section in ['my-courses', 'classrooms']) {
    testWidgets('a private menu selection survives login ($section)', (
      tester,
    ) async {
      final target = '${RoutePath.home}?section=$section';
      final router = await _pumpHarness(tester, unauthenticated);
      router.go(target);
      await tester.pump();
      final login = router.routeInformationProvider.value.uri;
      expect(login.path, RoutePath.login);
      expect(login.queryParameters['redirect'], target);
      final authed = await _pumpHarness(
        tester,
        completedEntry,
        initialLocation: login.toString(),
      );
      await tester.pump();
      expect(authed.routeInformationProvider.value.uri.toString(), target);
    });
  }

  for (final target in [
    '/course/course-preview',
    RoutePath.qualityAssurance,
    '${RoutePath.journey}?section=intro',
    '${RoutePath.journey}?section=education',
    '${RoutePath.journey}?section=offers',
  ]) {
    testWidgets('anonymous boot preserves public menu target $target', (
      tester,
    ) async {
      final router = await _pumpHarness(
        tester,
        unauthenticated,
        initialLocation: Uri(
          path: RoutePath.boot,
          queryParameters: {'redirect': target},
        ).toString(),
      );
      await tester.pump();
      expect(router.routeInformationProvider.value.uri.toString(), target);
    });
  }

  testWidgets('a hidden offer menu cannot be entered by a deep link', (
    tester,
  ) async {
    final router = await _pumpHarness(
      tester,
      completedEntry,
      appConfig: freeLearnerIosConfig,
      initialLocation: '${RoutePath.journey}?section=offers',
    );
    await tester.pump();
    expect(
      router.routeInformationProvider.value.uri.toString(),
      RoutePath.journey,
    );
  });

  testWidgets('completed backend entry redirects away from login to home', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, completedEntry);

    router.go(RoutePath.login);
    await tester.pump();

    expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
  });

  testWidgets(
    'reactivation eligible members may open membership checkout reactivation flow',
    (tester) async {
      final router = await _pumpHarness(tester, reactivationEligibleEntry);

      router.go('${RoutePath.checkoutMembership}?flow=reactivation');
      await tester.pump();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, RoutePath.checkoutMembership);
      expect(uri.queryParameters['flow'], 'reactivation');
    },
  );

  testWidgets('anonymous order return survives login, a fresh app bootstrap, and authentication', (tester) async {
    const target='/checkout/return?purchase_order_id=order-A&session_id=cs_A';
    final first=await _pumpHarness(tester, unauthenticated, initialLocation:target);
    await tester.pumpAndSettle();
    final login=first.routeInformationProvider.value.uri;
    expect(login.path, RoutePath.login);
    await tester.pumpWidget(const SizedBox.shrink());
    final refreshed = await _pumpHarness(tester,completedEntry,initialLocation:login.toString());
    await tester.pumpAndSettle();
    final uri=refreshed.routeInformationProvider.value.uri;
    expect(uri.path,RoutePath.checkoutReturn);
    expect(uri.queryParameters,{'purchase_order_id':'order-A','session_id':'cs_A'});
  });
  testWidgets('signed-in customer keeps the referenced checkout return or cancel', (tester) async {
    final router=await _pumpHarness(tester, completedEntry);
    for (final target in ['/checkout/return?session_id=cs_legacy','/checkout/return?purchase_order_id=A&session_id=cs_new',
        '/checkout/cancel?purchase_order_id=A','/checkout/cancel']) {
      router.go(target);await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.toString(),target);
    }
  });
  testWidgets('active renewing members cannot open ordinary checkout', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, completedEntry);

    router.go(RoutePath.checkoutMembership);
    await tester.pump();

    expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
  });

  testWidgets(
    'completed backend entry may open valid special offer acquisition checkout',
    (tester) async {
      final router = await _pumpHarness(tester, completedEntry);
      final checkoutLocation = Uri(
        path: RoutePath.checkoutSpecialOfferAcquisition,
        queryParameters: const {
          'special_offer_id': 'offer-1',
          'acquisition_intent_id': 'intent-1',
          'acquisition_intent_token': 'token-1',
        },
      ).toString();

      router.go(checkoutLocation);
      await tester.pumpAndSettle();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, RoutePath.checkoutSpecialOfferAcquisition);
      expect(uri.queryParameters['special_offer_id'], 'offer-1');
      expect(uri.queryParameters['acquisition_intent_id'], 'intent-1');
      expect(uri.queryParameters['acquisition_intent_token'], 'token-1');
      expect(
        find.byKey(const ValueKey('special-offer-acquisition-checkout')),
        findsOneWidget,
      );
    },
  );

  testWidgets(
    'completed backend entry redirects away from invalid special offer acquisition checkout',
    (tester) async {
      final router = await _pumpHarness(tester, completedEntry);
      final checkoutLocation = Uri(
        path: RoutePath.checkoutSpecialOfferAcquisition,
        queryParameters: const {
          'special_offer_id': 'offer-1',
          'acquisition_intent_id': 'intent-1',
        },
      ).toString();

      router.go(checkoutLocation);
      await tester.pumpAndSettle();

      expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
    },
  );

  testWidgets('completed backend entry opens profile subscription management', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, completedEntry);

    router.goNamed(AppRoute.profileSubscription);
    await tester.pumpAndSettle();

    expect(
      router.routeInformationProvider.value.uri.path,
      RoutePath.profileSubscription,
    );
    expect(find.byKey(const ValueKey('profile-subscription')), findsOneWidget);
  });

  testWidgets(
    'free learner iOS release redirects commerce and privileged deep links',
    (tester) async {
      final cases = <String, String>{
        RoutePath.checkout: RoutePath.home,
        RoutePath.checkoutMembership: RoutePath.home,
        RoutePath.checkoutReturn: RoutePath.home,
        RoutePath.checkoutHostedCancel: RoutePath.home,
        RoutePath.checkoutSuccess: RoutePath.home,
        RoutePath.checkoutCancel: RoutePath.home,
        RoutePath.specialOfferWithId('offer-1'): RoutePath.home,
        RoutePath.subscribe: RoutePath.home,
        RoutePath.profileSubscription: RoutePath.profile,
        RoutePath.booking: RoutePath.home,
        RoutePath.teacherHome: RoutePath.home,
        RoutePath.teacherEditor: RoutePath.home,
        RoutePath.studio: RoutePath.home,
        RoutePath.studioProfile: RoutePath.home,
        RoutePath.admin: RoutePath.home,
        RoutePath.adminOperators: RoutePath.home,
        RoutePath.adminUsers: RoutePath.home,
        RoutePath.adminMedia: RoutePath.home,
        RoutePath.adminSettings: RoutePath.home,
      };

      final router = await _pumpHarness(
        tester,
        completedEntry,
        appConfig: freeLearnerIosConfig,
      );

      for (final entry in cases.entries) {
        router.go(entry.key);
        await tester.pumpAndSettle();

        expect(
          router.routeInformationProvider.value.uri.path,
          entry.value,
          reason: '${entry.key} should redirect to ${entry.value}',
        );
      }
    },
  );

  testWidgets(
    'free learner signup entry-state routes to create profile without checkout',
    (tester) async {
      final router = await _pumpHarness(
        tester,
        freeLearnerSignupOnboardingNeeded,
        appConfig: freeLearnerIosConfig,
      );

      router.go(RoutePath.home);
      await tester.pumpAndSettle();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, RoutePath.createProfile);
      expect(uri.path, isNot(RoutePath.checkoutMembership));
      expect(uri.path, isNot(RoutePath.login));
      expect(uri.path, isNot(RoutePath.signup));
    },
  );

  testWidgets(
    'free learner iOS release routes payment-needed users away from checkout',
    (tester) async {
      final router = await _pumpHarness(
        tester,
        paymentNeeded,
        appConfig: freeLearnerIosConfig,
      );

      router.go(RoutePath.home);
      await tester.pumpAndSettle();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, RoutePath.login);
      expect(uri.path, isNot(RoutePath.checkoutMembership));
    },
  );

  testWidgets(
    'StoreKit validation iOS release allows membership and blocks package commerce',
    (tester) async {
      final router = await _pumpHarness(
        tester,
        paymentNeeded,
        appConfig: storeKitValidationIosConfig,
      );

      router.go(RoutePath.checkoutMembership);
      await tester.pumpAndSettle();
      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.checkoutMembership,
      );

      router.go(
        '${RoutePath.checkoutSpecialOfferAcquisition}?special_offer_id=offer-1&acquisition_intent_id=intent-1&acquisition_intent_token=token-1',
      );
      await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.path, RoutePath.home);

      router.go(RoutePath.specialOfferWithId('offer-1'));
      await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
    },
  );

  testWidgets(
    'StoreKit premium UI validation blocks offers and hosted checkout',
    (tester) async {
      final router = await _pumpHarness(
        tester,
        paymentNeeded,
        appConfig: storeKitPremiumUiValidationIosConfig,
      );

      router.go(RoutePath.checkoutMembership);
      await tester.pumpAndSettle();
      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.checkoutMembership,
      );

      router.go(RoutePath.specialOfferWithId('offer-1'));
      await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.path, RoutePath.home);

      router.go(RoutePath.checkout);
      await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.path, RoutePath.home);

      router.go(
        '${RoutePath.checkoutSpecialOfferAcquisition}?special_offer_id=offer-1&acquisition_intent_id=intent-1&acquisition_intent_token=token-1',
      );
      await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
    },
  );

  testWidgets(
    'full StoreKit iOS postures allow native commerce routes and block hosted checkout',
    (tester) async {
      for (final config in <AppConfig>[
        storeKitFullReviewIosConfig,
        storeKitFullOpenProductionValidationIosConfig,
      ]) {
        final router = await _pumpHarness(
          tester,
          paymentNeeded,
          appConfig: config,
        );
        final offerPath = RoutePath.specialOfferWithId('offer-1');

        router.go(RoutePath.checkoutMembership);
        await tester.pumpAndSettle();
        expect(
          router.routeInformationProvider.value.uri.path,
          RoutePath.checkoutMembership,
          reason: config.releasePosture,
        );

        router.go(
          '${RoutePath.checkoutSpecialOfferAcquisition}?special_offer_id=offer-1&acquisition_intent_id=intent-1&acquisition_intent_token=token-1',
        );
        await tester.pumpAndSettle();
        expect(
          router.routeInformationProvider.value.uri.path,
          RoutePath.checkoutSpecialOfferAcquisition,
          reason: config.releasePosture,
        );

        router.go('$offerPath?offer_link=opaque');
        await tester.pumpAndSettle();
        expect(
          router.routeInformationProvider.value.uri.path,
          offerPath,
          reason: config.releasePosture,
        );

        router.go(RoutePath.checkout);
        await tester.pumpAndSettle();
        expect(
          router.routeInformationProvider.value.uri.path,
          RoutePath.home,
          reason: config.releasePosture,
        );

        router.go(RoutePath.checkoutReturn);
        await tester.pumpAndSettle();
        expect(
          router.routeInformationProvider.value.uri.path,
          RoutePath.home,
          reason: config.releasePosture,
        );
      }
    },
  );

  testWidgets(
    'external TestFlight beta may open profile subscription management',
    (tester) async {
      final router = await _pumpHarness(
        tester,
        completedEntry,
        betaFlags: externalTestFlightBetaFlags,
      );

      router.goNamed(AppRoute.profileSubscription);
      await tester.pumpAndSettle();

      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.profileSubscription,
      );
      expect(
        find.byKey(const ValueKey('profile-subscription')),
        findsOneWidget,
      );
    },
  );

  testWidgets(
    'internal iOS validation may open profile subscription management',
    (tester) async {
      final router = await _pumpHarness(
        tester,
        completedEntry,
        betaFlags: internalIosValidationFlags,
      );

      router.goNamed(AppRoute.profileSubscription);
      await tester.pumpAndSettle();

      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.profileSubscription,
      );
      expect(
        find.byKey(const ValueKey('profile-subscription')),
        findsOneWidget,
      );
    },
  );

  testWidgets('external TestFlight beta still blocks checkout start route', (
    tester,
  ) async {
    final router = await _pumpHarness(
      tester,
      paymentNeeded,
      betaFlags: externalTestFlightBetaFlags,
    );

    router.go(RoutePath.checkoutMembership);
    await tester.pumpAndSettle();

    expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
  });

  testWidgets(
    'internal iOS validation blocks reactivation checkout until explicitly enabled',
    (tester) async {
      final router = await _pumpHarness(
        tester,
        reactivationEligibleEntry,
        betaFlags: internalIosValidationFlags,
      );

      router.go('${RoutePath.checkoutMembership}?flow=reactivation');
      await tester.pumpAndSettle();

      expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
    },
  );

  testWidgets('frontend beta route policy does not hide deletion surfaces', (
    tester,
  ) async {
    final router = await _pumpHarness(
      tester,
      completedEntry,
      betaFlags: externalTestFlightBetaFlags,
    );

    router.go(RoutePath.settings);
    await tester.pumpAndSettle();

    expect(router.routeInformationProvider.value.uri.path, RoutePath.settings);
  });

  testWidgets('profile subscription route survives direct initial load', (
    tester,
  ) async {
    final router = await _pumpHarness(
      tester,
      completedEntry,
      initialLocation: RoutePath.profileSubscription,
    );
    await tester.pumpAndSettle();

    expect(
      router.routeInformationProvider.value.uri.path,
      RoutePath.profileSubscription,
    );
    expect(find.byKey(const ValueKey('profile-subscription')), findsOneWidget);
  });

  testWidgets(
    'profile subscription route survives direct load for payment-needed users',
    (tester) async {
      final router = await _pumpHarness(
        tester,
        paymentNeeded,
        initialLocation: RoutePath.profileSubscription,
      );
      await tester.pumpAndSettle();

      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.profileSubscription,
      );
      expect(
        find.byKey(const ValueKey('profile-subscription')),
        findsOneWidget,
      );
    },
  );

  testWidgets('public current route does not self-redirect', (tester) async {
    final router = await _pumpHarness(tester, unauthenticated);

    router.go(RoutePath.login);
    await tester.pump();
    final firstUri = router.routeInformationProvider.value.uri;

    await tester.pump();
    final secondUri = router.routeInformationProvider.value.uri;
    expect(firstUri.toString(), RoutePath.login);
    expect(secondUri.toString(), firstUri.toString());
  });

  for (final legalRoute in _legalRouteCases) {
    testWidgets('authenticated users remain on ${legalRoute.label}', (
      tester,
    ) async {
      final router = await _pumpHarness(tester, completedEntry);

      router.go(legalRoute.path);
      await tester.pumpAndSettle();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, legalRoute.path);
      expect(uri.path, isNot(RoutePath.home));
      expect(find.byType(legalRoute.pageType), findsOneWidget);
    });
  }

  for (final legalRoute in _legalRouteCases) {
    testWidgets('unauthenticated users remain on ${legalRoute.label}', (
      tester,
    ) async {
      final router = await _pumpHarness(tester, unauthenticated);

      router.go(legalRoute.path);
      await tester.pumpAndSettle();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, legalRoute.path);
      expect(uri.path, isNot(RoutePath.login));
      expect(find.byType(legalRoute.pageType), findsOneWidget);
    });
  }

  for (final legalRoute in _legalRouteCases) {
    testWidgets('authenticated boot redirect resolves to ${legalRoute.label}', (
      tester,
    ) async {
      final router = await _pumpHarness(tester, completedEntry);

      router.go(
        '${RoutePath.boot}?redirect=${Uri.encodeComponent(legalRoute.path)}',
      );
      await tester.pumpAndSettle();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, legalRoute.path);
      expect(uri.path, isNot(RoutePath.home));
      expect(uri.queryParameters.containsKey('redirect'), isFalse);
      expect(find.byType(legalRoute.pageType), findsOneWidget);
    });
  }

  for (final legalRoute in _legalRouteCases) {
    testWidgets(
      'unauthenticated boot redirect resolves to ${legalRoute.label}',
      (tester) async {
        final router = await _pumpHarness(tester, unauthenticated);

        router.go(
          '${RoutePath.boot}?redirect=${Uri.encodeComponent(legalRoute.path)}',
        );
        await tester.pumpAndSettle();

        final uri = router.routeInformationProvider.value.uri;
        expect(uri.path, legalRoute.path);
        expect(uri.path, isNot(RoutePath.login));
        expect(uri.queryParameters.containsKey('redirect'), isFalse);
        expect(find.byType(legalRoute.pageType), findsOneWidget);
      },
    );
  }

  for (final legalRoute in _legalRouteCases) {
    testWidgets('entry-state loading remains on ${legalRoute.label}', (
      tester,
    ) async {
      final router = await _pumpHarness(tester, tentativeSession);

      router.go(legalRoute.path);
      await tester.pumpAndSettle();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, legalRoute.path);
      expect(uri.path, isNot(RoutePath.boot));
      expect(uri.path, isNot(RoutePath.login));
      expect(uri.toString(), isNot(contains('/boot?redirect=')));
      expect(find.byType(legalRoute.pageType), findsOneWidget);
    });
  }

  for (final legalRoute in _legalRouteCases) {
    testWidgets(
      'entry-state loading boot redirect resolves to ${legalRoute.label}',
      (tester) async {
        final router = await _pumpHarness(tester, tentativeSession);

        router.go(
          '${RoutePath.boot}?redirect=${Uri.encodeComponent(legalRoute.path)}',
        );
        await tester.pumpAndSettle();

        final uri = router.routeInformationProvider.value.uri;
        expect(uri.path, legalRoute.path);
        expect(uri.queryParameters.containsKey('redirect'), isFalse);
        expect(find.byType(legalRoute.pageType), findsOneWidget);
      },
    );
  }

  for (final sessionCase in preEntryLegalSessions.entries) {
    for (final legalRoute in _legalRouteCases) {
      testWidgets('${sessionCase.key} users remain on ${legalRoute.label}', (
        tester,
      ) async {
        final router = await _pumpHarness(tester, sessionCase.value);

        router.go(legalRoute.path);
        await tester.pumpAndSettle();

        final uri = router.routeInformationProvider.value.uri;
        expect(uri.path, legalRoute.path);
        expect(uri.path, isNot(RoutePath.checkoutMembership));
        expect(uri.path, isNot(RoutePath.createProfile));
        expect(uri.path, isNot(RoutePath.welcome));
        expect(find.byType(legalRoute.pageType), findsOneWidget);
      });
    }
  }

  for (final sessionCase in preEntryLegalSessions.entries) {
    for (final legalRoute in _legalRouteCases) {
      testWidgets(
        '${sessionCase.key} boot redirect resolves to ${legalRoute.label}',
        (tester) async {
          final router = await _pumpHarness(tester, sessionCase.value);

          router.go(
            '${RoutePath.boot}?redirect=${Uri.encodeComponent(legalRoute.path)}',
          );
          await tester.pumpAndSettle();

          final uri = router.routeInformationProvider.value.uri;
          expect(uri.path, legalRoute.path);
          expect(uri.queryParameters.containsKey('redirect'), isFalse);
          expect(find.byType(legalRoute.pageType), findsOneWidget);
        },
      );
    }
  }

  testWidgets(
    'payment-needed entry state redirects private routes to membership checkout',
    (tester) async {
      AveliObservability.resetForTesting();
      final router = await _pumpHarness(tester, paymentNeeded);

      router.go(RoutePath.home);
      await tester.pump();

      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.checkoutMembership,
      );
      final trace = _lastRouteDecisionTraceData();
      expect(trace['final_route'], RoutePath.checkoutMembership);
      expect(
        trace['decision_reason_class'],
        RouteDecisionReasonClass.needsPaymentCheckout,
      );
      expect(trace['decision_path'], contains('membership_checkout_selected'));
      expect(_hasEvaluatedCondition(trace, 'needs_payment', true), isTrue);
      final inputState = trace['input_state']! as Map<String, Object?>;
      expect(inputState['membership_active'], isFalse);
      expect(inputState['can_enter_app'], isFalse);
    },
  );

  testWidgets(
    'fresh users needing onboarding and payment route to checkout first',
    (tester) async {
      final router = await _pumpHarness(
        tester,
        ordinaryPaymentAndOnboardingNeeded,
      );

      router.go(RoutePath.home);
      await tester.pump();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, RoutePath.checkoutMembership);
      expect(uri.path, isNot(RoutePath.createProfile));
      expect(uri.queryParameters.containsKey('referral_code'), isFalse);
    },
  );

  testWidgets(
    'invitation query outside legacy invite entry does not override payment precedence',
    (tester) async {
      final router = await _pumpHarness(
        tester,
        ordinaryPaymentAndOnboardingNeeded,
      );

      router.go('${RoutePath.home}?invitation_code=INV123');
      await tester.pump();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, RoutePath.checkoutMembership);
      expect(uri.queryParameters.containsKey('invitation_code'), isFalse);
    },
  );

  testWidgets(
    'inactive welcome-pending entry state routes to checkout before welcome',
    (tester) async {
      final router = await _pumpHarness(tester, welcomeAndPaymentNeeded);

      router.go(RoutePath.home);
      await tester.pump();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, RoutePath.checkoutMembership);
      expect(uri.path, isNot(RoutePath.welcome));
    },
  );

  testWidgets(
    'invitation query outside canonical invite route does not bypass payment guard',
    (tester) async {
      final router = await _pumpHarness(tester, paymentNeeded);

      router.go(
        '${RoutePath.courseWithSlug('invited-course')}?invitation_code=INV123',
      );
      await tester.pump();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, RoutePath.checkoutMembership);
      expect(uri.queryParameters.containsKey('invitation_code'), isFalse);
    },
  );

  testWidgets('/subscribe forwards to membership checkout', (tester) async {
    final router = await _pumpHarness(tester, paymentNeeded);

    router.go(RoutePath.subscribe);
    await tester.pump();

    expect(
      router.routeInformationProvider.value.uri.path,
      RoutePath.checkoutMembership,
    );
  });

  testWidgets(
    'incomplete onboarding redirects private routes to create profile',
    (tester) async {
      final router = await _pumpHarness(tester, onboardingNeeded);

      router.go(RoutePath.home);
      await tester.pump();

      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.createProfile,
      );
    },
  );

  testWidgets('onboarding allows create-profile route', (tester) async {
    final router = await _pumpHarness(tester, onboardingNeeded);

    router.go(RoutePath.createProfile);
    await tester.pump();

    expect(
      router.routeInformationProvider.value.uri.path,
      RoutePath.createProfile,
    );
  });

  testWidgets('incomplete onboarding blocks welcome until profile is created', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, onboardingNeeded);

    router.go(RoutePath.welcome);
    await tester.pump();

    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, RoutePath.createProfile);
    expect(uri.path, isNot(RoutePath.welcome));

    await tester.pump();
    expect(
      router.routeInformationProvider.value.uri.path,
      RoutePath.createProfile,
    );
  });

  testWidgets('welcome-pending onboarding allows welcome route', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, welcomePending);

    router.go(RoutePath.welcome);
    await tester.pump();

    expect(router.routeInformationProvider.value.uri.path, RoutePath.welcome);
  });

  testWidgets('welcome-pending onboarding blocks create-profile fallback', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, welcomePending);

    router.go(RoutePath.createProfile);
    await tester.pump();

    expect(router.routeInformationProvider.value.uri.path, RoutePath.welcome);
  });

  testWidgets(
    'welcome-pending onboarding redirects private routes to welcome',
    (tester) async {
      AveliObservability.resetForTesting();
      final router = await _pumpHarness(tester, welcomePending);

      router.go(RoutePath.home);
      await tester.pump();

      expect(router.routeInformationProvider.value.uri.path, RoutePath.welcome);
      final trace = _lastRouteDecisionTraceData();
      expect(trace['final_route'], RoutePath.welcome);
      expect(
        trace['decision_reason_class'],
        RouteDecisionReasonClass.needsWelcome,
      );
      expect(trace['decision_path'], contains('welcome_selected'));
      expect(_hasEvaluatedCondition(trace, 'needs_welcome', true), isTrue);
    },
  );

  testWidgets('invitation query outside canonical route is not persisted', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, welcomePending);

    router.go('${RoutePath.home}?invitation_code=INV123');
    await tester.pump();

    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, RoutePath.welcome);
    expect(uri.queryParameters.containsKey('invitation_code'), isFalse);
  });

  testWidgets('tentative sessions stabilize on boot while hydrating', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, tentativeSession);

    router.go(RoutePath.home);
    await tester.pump();

    final firstUri = router.routeInformationProvider.value.uri;
    expect(firstUri.path, RoutePath.boot);
    expect(firstUri.queryParameters['redirect'], RoutePath.home);

    await tester.pump();
    expect(router.routeInformationProvider.value.uri.path, RoutePath.boot);
  });

  testWidgets(
    'checkout return waits for auth recovery before owning resolution',
    (tester) async {
      final router = await _pumpHarness(tester, tentativeSession);

      router.go('${RoutePath.checkoutReturn}?session_id=cs_return');
      await tester.pump();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, RoutePath.boot);
      expect(
        readAuthRedirect(uri),
        '${RoutePath.checkoutReturn}?session_id=cs_return',
      );
    },
  );

  testWidgets(
    'checkout success waits for auth recovery before owning resolution',
    (tester) async {
      final router = await _pumpHarness(tester, tentativeSession);

      router.go('${RoutePath.checkoutSuccess}?session_id=cs_success');
      await tester.pump();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, RoutePath.boot);
      expect(
        readAuthRedirect(uri),
        '${RoutePath.checkoutSuccess}?session_id=cs_success',
      );
    },
  );

  testWidgets(
    'checkout resolver surfaces still hydrate through boot without session id',
    (tester) async {
      final router = await _pumpHarness(tester, tentativeSession);

      router.go(RoutePath.checkoutReturn);
      await tester.pump();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, RoutePath.boot);
      expect(uri.queryParameters['redirect'], RoutePath.checkoutReturn);
    },
  );

  testWidgets('boot sends unauthenticated private redirects to login', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, unauthenticated);

    router.go(
      '${RoutePath.boot}?redirect=${Uri.encodeComponent(RoutePath.home)}',
    );
    await tester.pump();

    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, RoutePath.login);
    expect(uri.queryParameters['redirect'], RoutePath.home);
  });

  testWidgets('boot does not move reset token redirect into login', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, unauthenticated);
    const resetLocation = '${RoutePath.resetPassword}?token=do-not-leak';

    router.go(
      '${RoutePath.boot}?redirect=${Uri.encodeComponent(resetLocation)}',
    );
    await tester.pump();

    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, RoutePath.resetPassword);
    expect(uri.queryParameters['token'], 'do-not-leak');
    expect(uri.path, isNot(RoutePath.login));
    expect(uri.queryParameters.containsKey('redirect'), isFalse);
    expect(uri.toString(), isNot(contains('/login?redirect=')));
  });

  testWidgets('boot does not move public offer redirect into login', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, unauthenticated);
    const offerLocation = '/offers/offer-1?offer_link=opaque';

    router.go(
      '${RoutePath.boot}?redirect=${Uri.encodeComponent(offerLocation)}',
    );
    await tester.pump();

    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, '/offers/offer-1');
    expect(uri.queryParameters['offer_link'], 'opaque');
    expect(uri.path, isNot(RoutePath.login));
    expect(uri.queryParameters.containsKey('redirect'), isFalse);
    expect(uri.toString(), isNot(contains('/login?redirect=')));
  });

  testWidgets('boot does not move public teacher redirect into login', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, unauthenticated);
    final teacherLocation = RoutePath.teacherProfileWithId('teacher-1');

    router.go(
      '${RoutePath.boot}?redirect=${Uri.encodeComponent(teacherLocation)}',
    );
    await tester.pump();

    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, teacherLocation);
    expect(uri.path, isNot(RoutePath.login));
    expect(uri.queryParameters.containsKey('redirect'), isFalse);
    expect(uri.toString(), isNot(contains('/login?redirect=')));
  });

  testWidgets('boot does not move public landing redirect into login', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, unauthenticated);

    router.go(
      '${RoutePath.boot}?redirect=${Uri.encodeComponent(RoutePath.landingRoot)}',
    );
    await tester.pump();

    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, RoutePath.landingRoot);
    expect(uri.path, isNot(RoutePath.login));
    expect(uri.queryParameters.containsKey('redirect'), isFalse);
    expect(uri.toString(), isNot(contains('/login?redirect=')));
  });

  testWidgets('boot does not move /landing redirect into login', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, unauthenticated);

    router.go(
      '${RoutePath.boot}?redirect=${Uri.encodeComponent(RoutePath.landing)}',
    );
    await tester.pump();

    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, RoutePath.landing);
    expect(uri.path, isNot(RoutePath.login));
    expect(uri.queryParameters.containsKey('redirect'), isFalse);
    expect(uri.toString(), isNot(contains('/login?redirect=')));
  });

  testWidgets('boot sends missing entry state to login with public redirect', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, unauthenticated);

    router.go(
      '${RoutePath.boot}?redirect=${Uri.encodeComponent(RoutePath.checkoutSuccess)}',
    );
    await tester.pump();

    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, RoutePath.login);
    expect(uri.queryParameters['redirect'], RoutePath.checkoutSuccess);
  });

  testWidgets('boot sends completed backend entry to home', (tester) async {
    final router = await _pumpHarness(tester, completedEntry);

    router.go(RoutePath.boot);
    await tester.pump();

    expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
  });


  testWidgets(
    'the email link survives boot: a cold arrival on a Classroom lands there',
    (tester) async {
      const classroomLocation = '/classrooms/classroom-1';
      final router = await _pumpHarness(
        tester,
        entryLoading,
        initialLocation: classroomLocation,
      );
      await tester.pump();
      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.boot,
        reason: 'the deep link should be held at boot while entry state loads',
      );
      expect(
        router.routeInformationProvider.value.uri.queryParameters['redirect'],
        classroomLocation,
        reason: 'boot must carry the target it was given',
      );

      final bootLocation = router.routeInformationProvider.value.uri.toString();
      final settled = await _pumpHarness(
        tester,
        completedEntry,
        initialLocation: bootLocation,
      );
      await tester.pump();
      await tester.pump();

      expect(
        settled.routeInformationProvider.value.uri.path,
        classroomLocation,
      );
      expect(
        settled.routeInformationProvider.value.uri.path,
        isNot(RoutePath.home),
      );
      expect(find.byKey(const ValueKey('classroom')), findsOneWidget);
    },
  );

  testWidgets('boot without a redirect still goes to home', (tester) async {
    final router = await _pumpHarness(tester, completedEntry);

    router.go(RoutePath.boot);
    await tester.pump();

    expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
  });

  testWidgets('an off-site boot redirect is refused, and she lands on home', (
    tester,
  ) async {
    const hostile = <String>[
      'https://evil.example/steal',
      '//evil.example/steal',
      r'/\evil.example/steal',
      'javascript:alert(1)',
      'not-a-path',
      '',
    ];

    for (final target in hostile) {
      final router = await _pumpHarness(tester, completedEntry);
      router.go(
        Uri(
          path: RoutePath.boot,
          queryParameters: {'redirect': target},
        ).toString(),
      );
      await tester.pump();
      await tester.pump();

      final uri = router.routeInformationProvider.value.uri;
      expect(
        uri.path,
        RoutePath.home,
        reason: 'redirect=$target must not be honoured',
      );
      expect(uri.host, isEmpty, reason: 'redirect=$target left the app origin');
    }
  });

  testWidgets('a boot redirect pointing back at entry never loops', (
    tester,
  ) async {
    const loops = <String>[
      RoutePath.boot,
      RoutePath.login,
      RoutePath.signup,
      RoutePath.createProfile,
      RoutePath.welcome,
      RoutePath.checkoutMembership,
    ];

    for (final target in loops) {
      final router = await _pumpHarness(tester, completedEntry);
      router.go(
        Uri(
          path: RoutePath.boot,
          queryParameters: {'redirect': target},
        ).toString(),
      );
      await tester.pump();
      await tester.pump();

      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.home,
        reason: 'redirect=$target must not be honoured',
      );
    }
  });

  testWidgets(
    'a boot redirect to a route she may not reach does not bypass the access '
    'logic',
    (tester) async {
      final router = await _pumpHarness(
        tester,
        completedEntry,
        betaFlags: externalTestFlightBetaFlags,
      );
      router.go(RoutePath.admin);
      await tester.pump();
      await tester.pump();
      expect(router.routeInformationProvider.value.uri.path, RoutePath.home);

      router.go(
        Uri(
          path: RoutePath.boot,
          queryParameters: {'redirect': RoutePath.admin},
        ).toString(),
      );
      await tester.pump();
      await tester.pump();

      expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
      expect(find.byKey(const ValueKey('admin')), findsNothing);
    },
  );

  testWidgets('a signed-in visitor on the login page still goes to home', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, completedEntry);

    router.go(RoutePath.login);
    await tester.pump();
    expect(router.routeInformationProvider.value.uri.path, RoutePath.home);

    router.go(
      Uri(
        path: RoutePath.login,
        queryParameters: {'redirect': '/classrooms/classroom-1'},
      ).toString(),
    );
    await tester.pump();
    await tester.pump();
    expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
  });

  testWidgets('public checkout success remains accessible while logged out', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, unauthenticated);

    router.go(RoutePath.checkoutSuccess);
    await tester.pump();

    expect(
      router.routeInformationProvider.value.uri.path,
      RoutePath.checkoutSuccess,
    );
  });

  testWidgets(
    'checkout success route does not override backend payment state',
    (tester) async {
      final router = await _pumpHarness(tester, paymentNeeded);

      router.go(RoutePath.checkoutSuccess);
      await tester.pump();

      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.checkoutSuccess,
      );

      router.go(RoutePath.home);
      await tester.pump();

      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.checkoutMembership,
      );
    },
  );

  testWidgets(
    'checkout return routes directly to create profile after entry refresh',
    (tester) async {
      final router = await _pumpHarness(tester, onboardingNeeded);

      router.go(RoutePath.checkoutReturn);
      await tester.pump();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, RoutePath.createProfile);
      expect(uri.path, isNot(RoutePath.welcome));
      expect(uri.path, isNot(RoutePath.home));
      expect(uri.path, isNot(RoutePath.login));
      expect(uri.path, isNot(RoutePath.checkoutMembership));

      await tester.pump();
      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.createProfile,
      );
      expect(
        canonicalHashRouteLocation(
          router.routeInformationProvider.value.uri.toString(),
        ),
        '/#/create-profile',
      );
    },
  );

  testWidgets(
    'checkout success routes directly to create profile after entry refresh',
    (tester) async {
      final router = await _pumpHarness(tester, onboardingNeeded);

      router.go(RoutePath.checkoutSuccess);
      await tester.pump();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, RoutePath.createProfile);
      expect(uri.path, isNot(RoutePath.welcome));
      expect(uri.path, isNot(RoutePath.home));
      expect(uri.path, isNot(RoutePath.login));
      expect(uri.path, isNot(RoutePath.checkoutMembership));

      await tester.pump();
      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.createProfile,
      );
    },
  );


  const junkBootRedirects = <String>[
    '_=_',
    'hem',
    'sektion-2',
  ];

  for (final junk in junkBootRedirects) {
    testWidgets(
      'an anonymous visitor whose boot redirect is the junk "$junk" lands on '
      'landing',
      (tester) async {
        final router = await _pumpHarness(tester, unauthenticated);

        router.go(
          Uri(
            path: RoutePath.boot,
            queryParameters: {'redirect': junk},
          ).toString(),
        );
        await tester.pump();
        await tester.pump();

        final uri = router.routeInformationProvider.value.uri;
        expect(uri.path, RoutePath.landingRoot);
        expect(uri.path, isNot(RoutePath.login));
        expect(uri.host, isEmpty);
        expect(uri.queryParameters.containsKey('redirect'), isFalse);
      },
    );
  }


  testWidgets('bare boot with no redirect parameter still resolves to login', (
    tester,
  ) async {
    final router = await _pumpHarness(tester, unauthenticated);

    router.go(RoutePath.boot);
    await tester.pump();
    await tester.pump();

    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, RoutePath.login);
    expect(uri.path, isNot(RoutePath.landingRoot));
    expect(uri.queryParameters.containsKey('redirect'), isFalse);
  });

  testWidgets('a present but refused redirect parameter resolves to landing', (
    tester,
  ) async {
    const refused = <String>[
      '_=_',
      'hem',
      'sektion-2',
      'not-a-path',
      'https://evil.example/steal',
      '',
    ];

    for (final target in refused) {
      final router = await _pumpHarness(tester, unauthenticated);
      router.go(
        Uri(
          path: RoutePath.boot,
          queryParameters: {'redirect': target},
        ).toString(),
      );
      await tester.pump();
      await tester.pump();

      final uri = router.routeInformationProvider.value.uri;
      expect(
        uri.path,
        RoutePath.landingRoot,
        reason: 'redirect=$target arrived on the web and must reach landing',
      );
      expect(uri.path, isNot(RoutePath.login));
      expect(uri.host, isEmpty);
      expect(uri.queryParameters.containsKey('redirect'), isFalse);
    }
  });

  testWidgets('the refused boot target is traced as refused, not as protected', (
    tester,
  ) async {
    AveliObservability.resetForTesting();
    final router = await _pumpHarness(tester, unauthenticated);

    router.go(
      Uri(
        path: RoutePath.boot,
        queryParameters: const {'redirect': '_=_'},
      ).toString(),
    );
    await tester.pump();
    await tester.pump();

    expect(
      router.routeInformationProvider.value.uri.path,
      RoutePath.landingRoot,
    );

    final trace = _routeDecisionTraceForInput(RoutePath.boot);
    expect(trace['final_route'], RoutePath.landingRoot);
    expect(
      trace['decision_reason_class'],
      RouteDecisionReasonClass.publicRouteAllowed,
    );
    expect(trace['decision_path'], contains('boot_redirect_target_refused'));
    expect(trace['decision_path'], contains('landing_selected'));
    expect(trace['decision_path'], isNot(contains('login_selected')));
    expect(
      trace['decision_path'],
      isNot(contains('protected_boot_redirect_target')),
    );
    expect(
      _hasEvaluatedCondition(trace, 'boot_redirect_target_present', true),
      isTrue,
    );
    expect(
      _hasEvaluatedCondition(trace, 'boot_redirect_target_usable', false),
      isTrue,
    );
    expect(
      _traceNamesCondition(trace, 'boot_redirect_requires_auth'),
      isFalse,
      reason: 'no authentication was required: the target was refused',
    );
  });

  testWidgets('the absent boot target keeps the trace it has on origin/main', (
    tester,
  ) async {
    AveliObservability.resetForTesting();
    final router = await _pumpHarness(tester, unauthenticated);

    router.go(RoutePath.boot);
    await tester.pump();
    await tester.pump();

    expect(router.routeInformationProvider.value.uri.path, RoutePath.login);

    final trace = _routeDecisionTraceForInput(RoutePath.boot);
    expect(trace['final_route'], RoutePath.login);
    expect(
      trace['decision_reason_class'],
      RouteDecisionReasonClass.missingEntryStateLogin,
    );
    expect(
      trace['decision_path'],
      containsAllInOrder(<String>[
        'entry_state_missing',
        'protected_boot_redirect_target',
        'login_selected',
      ]),
    );
    expect(
      _hasEvaluatedCondition(trace, 'boot_redirect_requires_auth', true),
      isTrue,
    );
    expect(
      _traceNamesCondition(trace, 'boot_redirect_target_present'),
      isFalse,
    );
  });


  testWidgets(
    'a protected boot redirect still sends the anonymous visitor to login, '
    'carrying the target',
    (tester) async {
      const protectedTargets = <String>[
        RoutePath.home,
        '/classrooms/classroom-1',
        RoutePath.profile,
        RoutePath.settings,
        RoutePath.admin,
        RoutePath.checkoutMembership,
        RoutePath.teacherHome,
        '/lesson/lesson-1',
      ];

      for (final target in protectedTargets) {
        final router = await _pumpHarness(tester, unauthenticated);
        router.go(
          Uri(
            path: RoutePath.boot,
            queryParameters: {'redirect': target},
          ).toString(),
        );
        await tester.pump();
        await tester.pump();

        final uri = router.routeInformationProvider.value.uri;
        expect(
          uri.path,
          RoutePath.login,
          reason: 'redirect=$target must still require identity',
        );
        expect(
          uri.queryParameters['redirect'],
          target,
          reason: 'redirect=$target must reach login unchanged',
        );
      }
    },
  );

  testWidgets(
    'a protected boot redirect keeps its query byte for byte on the way to '
    'login',
    (tester) async {
      const target = '/classrooms/classroom-1?lesson=3&from=mejl';
      final router = await _pumpHarness(tester, unauthenticated);

      router.go(
        Uri(
          path: RoutePath.boot,
          queryParameters: const {'redirect': target},
        ).toString(),
      );
      await tester.pump();
      await tester.pump();

      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, RoutePath.login);
      expect(uri.queryParameters['redirect'], target);
    },
  );

  testWidgets(
    'an off-site boot redirect is still refused for the anonymous visitor',
    (tester) async {
      const hostile = <String>[
        'https://evil.example/steal',
        '//evil.example/steal',
        r'/\evil.example/steal',
        'javascript:alert(1)',
        'not-a-path',
        '',
      ];

      for (final target in hostile) {
        final router = await _pumpHarness(tester, unauthenticated);
        router.go(
          Uri(
            path: RoutePath.boot,
            queryParameters: {'redirect': target},
          ).toString(),
        );
        await tester.pump();
        await tester.pump();

        final uri = router.routeInformationProvider.value.uri;
        expect(
          uri.host,
          isEmpty,
          reason: 'redirect=$target left the app origin',
        );
        expect(
          uri.queryParameters['redirect'],
          isNot(target),
          reason: 'redirect=$target was honoured as a target',
        );
        expect(
          uri.path,
          isNot(RoutePath.home),
          reason: 'redirect=$target reached protected content',
        );
      }
    },
  );
}
