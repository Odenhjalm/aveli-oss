import 'package:aveli/features/invitations/presentation/live_lesson_invitation.dart';
import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:url_launcher/url_launcher.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/deeplinks/deep_link_service.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/env/env_state.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/routing/route_session.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/acquisition/data/acquisition_repository.dart';
import 'package:aveli/features/payments/presentation/embedded_membership_checkout_surface.dart';
import 'package:aveli/features/paywall/application/checkout_flow.dart';
import 'package:aveli/features/paywall/application/membership_upgrade_offers.dart';
import 'package:aveli/features/payments/presentation/membership_upgrade_offer.dart';
import 'package:aveli/features/paywall/application/storekit_membership_controller.dart';
import 'package:aveli/features/paywall/application/storekit_trial_authority.dart';
import 'package:aveli/features/paywall/data/checkout_api.dart';
import 'package:aveli/shared/navigation/account_entry_return.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/brand_logo_image.dart';
import 'package:aveli/shared/widgets/effects_backdrop_filter.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';

const double _membershipCheckoutCtaMaxWidth = 320;

final membershipCheckoutPlatformSupportProvider = Provider<bool>(
  (ref) => supportsEmbeddedMembershipCheckout,
);

class MembershipCheckoutScreen extends ConsumerStatefulWidget {
  const MembershipCheckoutScreen({
    super.key,
    this.acquisitionIntentId,
    this.acquisitionIntentToken,
  });

  final String? acquisitionIntentId;
  final String? acquisitionIntentToken;

  @override
  ConsumerState<MembershipCheckoutScreen> createState() =>
      _MembershipCheckoutScreenState();
}

class _MembershipCheckoutScreenState
    extends ConsumerState<MembershipCheckoutScreen> {
  static const Duration _entryStatePollInterval = Duration(milliseconds: 1500);
  static const Duration _entryStatePollTimeout = Duration(seconds: 15);

  String? _submittingInterval;
  String? _checkoutInterval;
  MembershipCheckoutLaunch? _checkoutLaunch;
  Uri? _checkoutSuccessUri;
  bool _isWaitingForBackendConfirmation = false;
  bool _backendSyncTimedOut = false;
  String? _backendSyncMessage;
  int _backendSyncGeneration = 0;
  bool _currentEntitlementRefreshInProgress = false;
  String? _lastCurrentEntitlementRefreshKey;
  bool _savingFreeElection = false;
  String? _freeElectionMessage;
  bool _freeElectionNeedsReconciliation = false;
  bool _resumeConfirmationAfterFreeElection = false;
  Future<EntryState?>? _entryStateRefresh;
  Timer? _entryStatePollTimeoutTimer;

  @override
  void dispose() {
    _backendSyncGeneration += 1;
    _entryStatePollTimeoutTimer?.cancel();
    _entryStatePollTimeoutTimer = null;
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final config = ref.watch(appConfigProvider);
    if (ref.watch(learnerReleaseUiPolicyProvider).hideCheckout) {
      return _buildFreeLearnerIosLockedScreen(context);
    }

    final envInfo = ref.watch(envInfoProvider);
    final authState = ref.watch(authControllerProvider);
    final entryState = authState.entryState;
    final envBlocked = envInfo.hasIssues;
    final stripeKeyMissing = config.stripePublishableKey.trim().isEmpty;
    final purchasesEnabled = config.purchasesEnabled;
    final platformSupported = ref.watch(membershipCheckoutPlatformSupportProvider);
    final showStoreKitProductDiagnostics =
        storeKitProductDiagnosticsVisibleForRuntime(
          iosRuntime: config.isIosOrientedRuntime,
          releasePosture: config.releasePosture,
        );
    final checkoutBlocked =
        envBlocked ||
        stripeKeyMissing ||
        !platformSupported ||
        !purchasesEnabled;
    final reactivationFlow = _isReactivationFlow(context);
    final canStartMembershipCheckout = reactivationFlow
        ? entryState?.membership?.canReactivate == true
        : entryState?.needsMembershipSettlement == true;

    if (config.isIosOrientedRuntime) {
      ref.listen<StoreKitMembershipState>(
        storeKitMembershipControllerProvider,
        (previous, next) {
          if (previous?.status == StoreKitMembershipStatus.succeeded ||
              next.status != StoreKitMembershipStatus.succeeded) {
            return;
          }
          _beginBackendEntryStatePolling(
            message: 'Aveli bekräftar medlemskapet innan du skickas vidare.',
          );
        },
      );
      _scheduleCurrentEntitlementEntryStateRefresh(
        entryState,
        reactivationFlow: reactivationFlow,
      );
      return _buildStoreKitMembershipScreen(
        context: context,
        envMessage: envInfo.hasIssues ? envInfo.message : null,
        subscriptionsEnabled: config.subscriptionsEnabled,
        purchasesEnabled: config.purchasesEnabled,
        entryStateAvailable: entryState != null,
        canStartMembershipCheckout: canStartMembershipCheckout,
        reactivationFlow: reactivationFlow,
        checkoutBlocked: envBlocked || !config.purchasesEnabled,
        showProductDiagnostics: showStoreKitProductDiagnostics,
      );
    }

    final callbackGeneration = _backendSyncGeneration;
    final callbackLaunch = _checkoutLaunch;
    return AppScaffold(
      title: 'Medlemskap',
      showHomeAction: false,
      disableBack: entryState?.needsPayment == true,
      useBasePage: false,
      contentPadding: EdgeInsets.zero,
      maxContentWidth: 1180,
      body: Stack(
        children: [
          LayoutBuilder(
            builder: (context, constraints) {
              final wide = constraints.maxWidth >= 900;
              return SingleChildScrollView(
                padding: EdgeInsets.fromLTRB(
                  wide ? 32 : 20,
                  wide ? 34 : 24,
                  wide ? 32 : 20,
                  wide ? 44 : 34,
                ),
                child: ConstrainedBox(
                  constraints: BoxConstraints(minHeight: constraints.maxHeight),
                  child: Align(
                    alignment: Alignment.topCenter,
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 1140),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          const _CheckoutLogo(),
                          gap24,
                          _ResponsiveCheckoutLayout(
                            promise: _MembershipPromise(
                              reactivationFlow: reactivationFlow,
                              upgradeFlow: entryState?.isFreeMembership == true,
                            ),
                            action: _CheckoutActionPanel(
                              upgradeFlow: entryState?.isFreeMembership == true,
                              envMessage: envInfo.hasIssues
                                  ? envInfo.message
                                  : null,
                              subscriptionsEnabled: config.subscriptionsEnabled,
                              purchasesEnabled: purchasesEnabled,
                              stripeKeyMissing: stripeKeyMissing,
                              platformSupported: platformSupported,
                              entryStateAvailable: entryState != null,
                              canStartMembershipCheckout:
                                  canStartMembershipCheckout,
                              reactivationFlow: reactivationFlow,
                              checkoutBlocked: checkoutBlocked,
                              checkoutLaunch: _checkoutLaunch,
                              checkoutInterval: _checkoutInterval,
                              submittingInterval: _submittingInterval,
                              backendSyncInProgress:
                                  _isWaitingForBackendConfirmation,
                              backendSyncTimedOut: _backendSyncTimedOut,
                              backendSyncMessage: _backendSyncMessage,
                              stripePublishableKey: config.stripePublishableKey,
                              onRequestLogin: () {
                                if (_ownsBackendSync(callbackGeneration)) {
                                  _redirectToLogin();
                                }
                              },
                              onStartCheckout: (interval) async {
                                if (!_ownsBackendSync(callbackGeneration)) {
                                  return;
                                }
                                await _startMembershipCheckout(interval);
                              },
                              onCheckoutRedirect: (uri) {
                                if (!_ownsBackendSync(callbackGeneration) ||
                                    !identical(callbackLaunch, _checkoutLaunch)) {
                                  return;
                                }
                                _handleCheckoutRedirect(uri);
                              },
                              onRetryBackendSync: () async {
                                if (!_ownsBackendSync(callbackGeneration)) {
                                  return;
                                }
                                await _retryBackendConfirmation();
                              },
                            ),
                          ),
                          if (entryState != null) const InvitedLessonCards(),
                          _buildFreeEntryChoice(),
                        ],
                      ),
                    ),
                  ),
                ),
              );
            },
          ),
        ],
      ),
    );
  }

  Widget _buildFreeEntryChoice() {
    final entry = ref.watch(authControllerProvider).entryState;
    if (entry?.membershipActive != false) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(top: 24),
      child: Column(
        children: [
          const Text(
            'Du kan välja att fortsätta som Nyfiken utan kostnad.',
            textAlign: TextAlign.center,
          ),
          const SizedBox(height: 8),
          OutlinedButton(
            onPressed:
                _savingFreeElection ||
                    _submittingInterval != null ||
                    _entryStateRefresh != null
                ? null
                : _continueWithoutCost,
            child: const Text('Fortsätt utan kostnad'),
          ),
          if (_savingFreeElection)
            const Padding(
              padding: EdgeInsets.all(8),
              child: CircularProgressIndicator(),
            ),
          if (_freeElectionMessage != null)
            Text(_freeElectionMessage!, textAlign: TextAlign.center),
        ],
      ),
    );
  }

  Future<void> _continueWithoutCost() async {
    if (!mounted ||
        _savingFreeElection ||
        _submittingInterval != null ||
        _entryStateRefresh != null ||
        ref.read(learnerReleaseUiPolicyProvider).hideCheckout ||
        ref.read(authControllerProvider).entryState?.membershipActive !=
            false) {
      return;
    }
    final generation = ++_backendSyncGeneration;
    setState(() {
      if (!_freeElectionNeedsReconciliation) {
        _resumeConfirmationAfterFreeElection =
            _isWaitingForBackendConfirmation || _backendSyncTimedOut;
      }
      _freeElectionNeedsReconciliation = true;
      _savingFreeElection = true;
      _freeElectionMessage = null;
      _backendSyncTimedOut = false;
    });
    try {
      await ref
          .read(apiClientProvider)
          .post<Map<String, dynamic>>(
            '/membership-tier-election',
            body: {'elected_tier': 'free'},
          );
    } catch (_) {
    }
    if (!mounted || generation != _backendSyncGeneration) return;
    await _reconcileFreeElection(generation);
  }

  Future<void> _reconcileFreeElection(int generation) async {
    var resumeConfirmation = false;
    try {
      final entry = await _refreshBackendEntryState();
      if (!mounted || generation != _backendSyncGeneration) return;
      if (entry == null) {
        _showFreeElectionReconciliationRetry();
      } else if (entry.membershipActive) {
        _finishFreeElection(entry);
        return;
      } else {
        setState(() {
          _freeElectionNeedsReconciliation = false;
          _isWaitingForBackendConfirmation = false;
          _backendSyncTimedOut = false;
          _freeElectionMessage =
              'Medlemskapet kunde inte bekräftas. Försök igen.';
        });
        resumeConfirmation =
            _resumeConfirmationAfterFreeElection &&
            entry.needsMembershipSettlement;
      }
    } catch (_) {
      if (mounted && generation == _backendSyncGeneration) {
        _showFreeElectionReconciliationRetry();
      }
    } finally {
      if (mounted && generation == _backendSyncGeneration) {
        setState(() => _savingFreeElection = false);
      }
    }
    if (mounted && generation == _backendSyncGeneration && resumeConfirmation) {
      unawaited(_retryBackendConfirmation());
    }
  }

  void _showFreeElectionReconciliationRetry() {
    setState(() {
      _isWaitingForBackendConfirmation = false;
      _backendSyncTimedOut = true;
      _backendSyncMessage =
          'Kunde inte kontrollera medlemskapet just nu. Försök igen.';
    });
  }

  void _finishFreeElection(EntryState entry) {
    setState(() {
      _freeElectionNeedsReconciliation = false;
      _resumeConfirmationAfterFreeElection = false;
      _isWaitingForBackendConfirmation = false;
      _backendSyncTimedOut = false;
      _backendSyncMessage = null;
      _checkoutLaunch = null;
      _checkoutInterval = null;
      _checkoutSuccessUri = null;
    });
    final target = entryStateRouteTarget(entry);
    final returnTarget = AccountEntryReturn.pending(context);
    context.go(returnTarget?.throughEntryStep(target) ?? target);
  }

  Future<EntryState?> _refreshBackendEntryState({bool reloadSession = false}) {
    final pending = _entryStateRefresh;
    if (pending != null) return pending;
    final auth = ref.read(authControllerProvider.notifier);
    final read = reloadSession
        ? auth.loadSession().then(
            (_) => mounted ? ref.read(authControllerProvider).entryState : null,
          )
        : auth.refreshEntryState();
    late final Future<EntryState?> refresh;
    refresh = read.whenComplete(() {
      if (mounted && identical(_entryStateRefresh, refresh)) {
        setState(() => _entryStateRefresh = null);
      }
    });
    setState(() {
      _entryStateRefresh = refresh;
    });
    return refresh;
  }

  Widget _buildFreeLearnerIosLockedScreen(BuildContext context) {
    return AppScaffold(
      title: 'Medlemskap',
      showHomeAction: false,
      useBasePage: false,
      contentPadding: EdgeInsets.zero,
      maxContentWidth: 1180,
      body: LayoutBuilder(
        builder: (context, constraints) {
          final wide = constraints.maxWidth >= 900;
          return SingleChildScrollView(
            padding: EdgeInsets.fromLTRB(
              wide ? 32 : 20,
              wide ? 34 : 24,
              wide ? 32 : 20,
              wide ? 44 : 34,
            ),
            child: ConstrainedBox(
              constraints: BoxConstraints(minHeight: constraints.maxHeight),
              child: Align(
                alignment: Alignment.topCenter,
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 760),
                  child: const Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      _CheckoutLogo(),
                      gap24,
                      _FreeLearnerIosMembershipLockedState(),
                    ],
                  ),
                ),
              ),
            ),
          );
        },
      ),
    );
  }

  Widget _buildStoreKitMembershipScreen({
    required BuildContext context,
    required String? envMessage,
    required bool subscriptionsEnabled,
    required bool purchasesEnabled,
    required bool entryStateAvailable,
    required bool canStartMembershipCheckout,
    required bool reactivationFlow,
    required bool checkoutBlocked,
    required bool showProductDiagnostics,
  }) {
    final storeKitState = ref.watch(storeKitMembershipControllerProvider);
    final storeKitController = ref.read(
      storeKitMembershipControllerProvider.notifier,
    );
    return AppScaffold(
      title: 'Medlemskap',
      showHomeAction: false,
      useBasePage: false,
      contentPadding: EdgeInsets.zero,
      maxContentWidth: 1180,
      body: LayoutBuilder(
        builder: (context, constraints) {
          final wide = constraints.maxWidth >= 900;
          return SingleChildScrollView(
            padding: EdgeInsets.fromLTRB(
              wide ? 32 : 20,
              wide ? 34 : 24,
              wide ? 32 : 20,
              wide ? 44 : 34,
            ),
            child: ConstrainedBox(
              constraints: BoxConstraints(minHeight: constraints.maxHeight),
              child: Align(
                alignment: Alignment.topCenter,
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 1140),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      const _CheckoutLogo(),
                      gap24,
                      _ResponsiveCheckoutLayout(
                        promise: _MembershipPromise(
                          reactivationFlow: reactivationFlow,
                          upgradeFlow: ref.watch(authControllerProvider).entryState?.isFreeMembership == true,
                          storeKitTrialAuthority: true,
                          showTrustLine: false,
                        ),
                        action: _StoreKitCheckoutActionPanel(
                          ordinarySignup: !reactivationFlow && isOrdinaryStoreKitSignup(ref.watch(authControllerProvider).entryState),
                          upgradeFlow: ref.watch(authControllerProvider).entryState?.isFreeMembership == true,
                          envMessage: envMessage,
                          subscriptionsEnabled: subscriptionsEnabled,
                          purchasesEnabled: purchasesEnabled,
                          entryStateAvailable: entryStateAvailable,
                          canStartMembershipCheckout:
                              canStartMembershipCheckout,
                          reactivationFlow: reactivationFlow,
                          checkoutBlocked: checkoutBlocked,
                          showProductDiagnostics: showProductDiagnostics,
                          state: storeKitState,
                          onRequestLogin: _redirectToLogin,
                          onStartPurchase: (interval) {
                            if (!_savingFreeElection) {
                              storeKitController.startPurchase(interval);
                            }
                          },
                          onRestorePurchases:
                              storeKitController.restorePurchases,
                          onRetryProducts: storeKitController.loadProducts,
                        ),
                      ),
                      _buildFreeEntryChoice(),
                    ],
                  ),
                ),
              ),
            ),
          );
        },
      ),
    );
  }

  Future<void> _startMembershipCheckout(String interval) async {
    if (!mounted ||
        _submittingInterval != null ||
        _savingFreeElection ||
        _entryStateRefresh != null ||
        _isWaitingForBackendConfirmation ||
        _freeElectionNeedsReconciliation) {
      return;
    }
    final config = ref.read(appConfigProvider);
    if (!ref.read(membershipCheckoutPlatformSupportProvider)) {
      _showMessage(
        'Inbyggd betalning är inte tillgänglig på den här plattformen.',
      );
      return;
    }
    if (config.stripePublishableKey.trim().isEmpty) {
      _showMessage('Stripe-konfiguration saknas. Betalningen kan inte starta.');
      return;
    }
    if (!config.purchasesEnabled) {
      _showMessage('Betalningar är inte tillgängliga i betaversionen.');
      return;
    }
    final reactivationFlow = _isReactivationFlow(context);
    final entryState = ref.read(authControllerProvider).entryState;
    if (reactivationFlow && entryState?.membership?.canReactivate != true) {
      _showMessage('Medlemskapet kan inte återaktiveras just nu.');
      return;
    }

    final returnPath = GoRouterState.of(context).uri.toString();
    final generation = ++_backendSyncGeneration;
    setState(() => _submittingInterval = interval);
    try {
      final api = ref.read(checkoutApiProvider);
      final launch = reactivationFlow
          ? await api.createMembershipReactivationCheckout()
          : await _resolveOnboardingMembershipCheckout(api, interval, generation);
      if (!_ownsBackendSync(generation) || launch == null) return;
      _presentCheckoutLaunch(
        launch,
        interval: reactivationFlow ? 'reactivation' : interval,
        returnPath: returnPath,
      );
    } catch (error, stackTrace) {
      if (!_ownsBackendSync(generation)) return;
      final failure = AppFailure.from(error, stackTrace);
      _showMessage(failure.message);
    } finally {
      if (_ownsBackendSync(generation)) {
        setState(() => _submittingInterval = null);
      }
    }
  }

  Future<MembershipCheckoutLaunch?> _resolveOnboardingMembershipCheckout(
    CheckoutApi api,
    String interval,
    int generation,
  ) async {
    if (_hasAcquisitionIntent) {
      return api.createMembershipCheckout(
        interval: interval,
        acquisitionIntentId: widget.acquisitionIntentId,
        acquisitionIntentToken: widget.acquisitionIntentToken,
      );
    }
    final recovery = await api.getOnboardingCheckoutState(interval: interval);
    if (!_ownsBackendSync(generation)) return null;
    switch (recovery.action) {
      case MembershipCheckoutRecoveryAction.resumeCheckout:
        final launch = recovery.launch;
        if (launch == null) {
          throw UnexpectedFailure(
            message: 'Betalningssvaret saknar återupptagningsdata.',
          );
        }
        return launch;
      case MembershipCheckoutRecoveryAction.restartCheckout:
        return api.createMembershipCheckout(
          interval: interval,
          acquisitionIntentId: widget.acquisitionIntentId,
          acquisitionIntentToken: widget.acquisitionIntentToken,
        );
      case MembershipCheckoutRecoveryAction.waitForSettlement:
        setState(() => _submittingInterval = null);
        _beginBackendEntryStatePolling(
          message:
              'Aveli väntar på den senaste betalningsbekräftelsen innan checkout kan startas igen.',
          initialDelay: recovery.retryDelay,
          ordinaryRecoveryInterval: interval,
        );
        return null;
      case MembershipCheckoutRecoveryAction.contactSupport:
        _showOrdinaryRecoveryRetry(
          interval,
          'Vi behöver kontrollera ditt senaste checkoutförsök innan en ny betalning kan startas. Kontakta support om det inte löser sig.',
        );
        return null;
      case MembershipCheckoutRecoveryAction.none:
        if (recovery.entryStateRefreshRequired) {
          setState(() => _submittingInterval = null);
          _beginBackendEntryStatePolling(
            message:
                'Medlemskapet uppdateras. Aveli kontrollerar kontostatus innan du skickas vidare.',
            initialDelay: recovery.retryDelay,
            ordinaryRecoveryInterval: interval,
          );
          return null;
        }
        return api.createMembershipCheckout(
          interval: interval,
          acquisitionIntentId: widget.acquisitionIntentId,
          acquisitionIntentToken: widget.acquisitionIntentToken,
        );
    }
  }

  bool _ownsBackendSync(int generation) =>
      mounted && generation == _backendSyncGeneration;

  void _presentCheckoutLaunch(
    MembershipCheckoutLaunch launch, {
    required String interval,
    required String returnPath,
  }) {
    ref.read(checkoutContextProvider.notifier).state = CheckoutContext(
      type: CheckoutItemType.membership,
      returnPath: returnPath,
    );
    ref.read(checkoutRedirectStateProvider.notifier).state = CheckoutRedirectState(
      status: CheckoutRedirectStatus.processing,
      sessionId: launch.sessionId,
      orderId: launch.orderId,
    );
    setState(() {
      _checkoutLaunch = launch;
      _checkoutInterval = interval;
      _checkoutSuccessUri = null;
      _isWaitingForBackendConfirmation = false;
      _backendSyncTimedOut = false;
      _backendSyncMessage = null;
    });
  }

  void _showOrdinaryRecoveryRetry(String interval, String message) {
    ref.read(checkoutContextProvider.notifier).state = null;
    ref.read(checkoutRedirectStateProvider.notifier).state = CheckoutRedirectState.idle;
    setState(() {
      _checkoutLaunch = null;
      _checkoutInterval = interval;
      _checkoutSuccessUri = null;
      _isWaitingForBackendConfirmation = false;
      _backendSyncTimedOut = true;
      _backendSyncMessage = message;
    });
  }

  Future<void> _retryOrdinaryRecovery(String interval) async {
    final generation = ++_backendSyncGeneration;
    final returnPath = GoRouterState.of(context).uri.toString();
    setState(() {
      _isWaitingForBackendConfirmation = true;
      _backendSyncTimedOut = false;
      _backendSyncMessage = 'Aveli kontrollerar checkout och kontostatus.';
    });
    try {
      final recovery = await ref
          .read(checkoutApiProvider)
          .getOnboardingCheckoutState(interval: interval);
      if (!_ownsBackendSync(generation)) return;
      final entry = await _refreshBackendEntryState();
      if (!_ownsBackendSync(generation)) return;
      if (entry == null) {
        throw UnexpectedFailure(message: 'Kontostatus saknas.');
      }
      if (_resumeConfirmationAfterFreeElection && entry.membershipActive) {
        _finishFreeElection(entry);
        return;
      }
      if (!entry.needsMembershipSettlement) {
        await _routeForward(entry);
        return;
      }
      switch (recovery.action) {
        case MembershipCheckoutRecoveryAction.resumeCheckout:
          final launch = recovery.launch;
          if (launch == null) {
            throw UnexpectedFailure(message: 'Återupptagningsdata saknas.');
          }
          _presentCheckoutLaunch(launch, interval: interval, returnPath: returnPath);
        case MembershipCheckoutRecoveryAction.restartCheckout:
        case MembershipCheckoutRecoveryAction.none:
          setState(() {
            _checkoutInterval = null;
            _isWaitingForBackendConfirmation = false;
            _backendSyncTimedOut = false;
            _backendSyncMessage = null;
          });
        case MembershipCheckoutRecoveryAction.contactSupport:
          _showOrdinaryRecoveryRetry(
            interval,
            'Vi behöver kontrollera ditt senaste checkoutförsök innan en ny betalning kan startas. Kontakta support om det inte löser sig.',
          );
        case MembershipCheckoutRecoveryAction.waitForSettlement:
          _showOrdinaryRecoveryRetry(
            interval,
            'Aveli väntar på den senaste betalningsbekräftelsen. Kontrollera igen om en stund.',
          );
      }
    } catch (_) {
      if (!_ownsBackendSync(generation)) return;
      _showOrdinaryRecoveryRetry(
        interval,
        'Kunde inte kontrollera medlemskapet just nu. Försök igen.',
      );
    }
  }

  bool get _hasAcquisitionIntent =>
      widget.acquisitionIntentId?.trim().isNotEmpty == true;

  void _beginBackendEntryStatePolling({
    required String message,
    Duration? initialDelay,
    String? ordinaryRecoveryInterval,
  }) {
    if (!mounted) return;
    if (_savingFreeElection || _freeElectionNeedsReconciliation) {
      _resumeConfirmationAfterFreeElection = true;
      return;
    }
    final pendingRefresh = _entryStateRefresh;
    if (pendingRefresh != null) {
      final generation = _backendSyncGeneration;
      void resume() {
        if (!mounted || generation != _backendSyncGeneration) return;
        _beginBackendEntryStatePolling(
          message: message,
          initialDelay: initialDelay,
          ordinaryRecoveryInterval: ordinaryRecoveryInterval,
        );
      }

      unawaited(pendingRefresh.then((_) => resume(), onError: (_) => resume()));
      return;
    }
    final generation = ++_backendSyncGeneration;
    if (mounted) {
      setState(() {
        _checkoutLaunch = null;
        _checkoutInterval = ordinaryRecoveryInterval;
        _checkoutSuccessUri = null;
        _isWaitingForBackendConfirmation = true;
        _backendSyncTimedOut = false;
        _backendSyncMessage = message;
      });
    }
    unawaited(
      _pollBackendEntryStateUntilReady(generation, initialDelay: initialDelay),
    );
  }

  void _scheduleCurrentEntitlementEntryStateRefresh(
    EntryState? entryState, {
    required bool reactivationFlow,
  }) {
    if (reactivationFlow ||
        entryState == null ||
        _currentEntitlementRefreshInProgress ||
        _savingFreeElection ||
        _freeElectionNeedsReconciliation ||
        _entryStateRefresh != null ||
        _isWaitingForBackendConfirmation) {
      return;
    }
    final refreshKey = _currentEntitlementRefreshKey(entryState);
    if (_lastCurrentEntitlementRefreshKey == refreshKey) return;
    _lastCurrentEntitlementRefreshKey = refreshKey;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted ||
          _savingFreeElection ||
          _freeElectionNeedsReconciliation ||
          _entryStateRefresh != null ||
          _isWaitingForBackendConfirmation) {
        return;
      }
      if (entryState.needsMembershipSettlement) {
        unawaited(_reconcileStoreKitCurrentEntitlement(refreshKey));
      } else {
        unawaited(_refreshEntryStateForCurrentEntitlement(refreshKey));
      }
    });
  }

  Future<void> _reconcileStoreKitCurrentEntitlement(String refreshKey) async {
    if (_currentEntitlementRefreshInProgress) return;
    _currentEntitlementRefreshInProgress = true;
    try {
      final storeKitState = ref.read(storeKitMembershipControllerProvider);
      await ref
          .read(storeKitMembershipControllerProvider.notifier)
          .reconcileCurrentEntitlements(
            force: storeKitState.status == StoreKitMembershipStatus.loading,
          );
    } catch (_) {
      if (_lastCurrentEntitlementRefreshKey == refreshKey) {
        _lastCurrentEntitlementRefreshKey = null;
      }
    } finally {
      _currentEntitlementRefreshInProgress = false;
    }
  }

  Future<void> _refreshEntryStateForCurrentEntitlement(
    String refreshKey,
  ) async {
    if (_currentEntitlementRefreshInProgress) return;
    final generation = _backendSyncGeneration;
    _currentEntitlementRefreshInProgress = true;
    try {
      final entryState = await _refreshBackendEntryState();
      if (!mounted ||
          generation != _backendSyncGeneration ||
          entryState == null) {
        return;
      }
      if (entryState.needsMembershipSettlement) return;
      await _routeForward(entryState);
    } catch (_) {
      if (_lastCurrentEntitlementRefreshKey == refreshKey) {
        _lastCurrentEntitlementRefreshKey = null;
      }
    } finally {
      _currentEntitlementRefreshInProgress = false;
    }
  }

  String _currentEntitlementRefreshKey(EntryState entryState) {
    return [
      entryState.canEnterApp,
      entryState.onboardingState,
      entryState.onboardingCompleted,
      entryState.membershipActive,
      entryState.needsOnboarding,
      entryState.needsPayment,
    ].join('|');
  }

  Future<void> _pollBackendEntryStateUntilReady(
    int generation, {
    Duration? initialDelay,
  }) async {
    if (initialDelay != null && initialDelay > Duration.zero) {
      await Future<void>.delayed(initialDelay);
    }
    if (!_ownsBackendSync(generation)) return;
    final deadline = Completer<void>();
    final timeout = Timer(_entryStatePollTimeout, deadline.complete);
    _entryStatePollTimeoutTimer?.cancel();
    _entryStatePollTimeoutTimer = timeout;
    Object? lastError;
    try {
      while (_ownsBackendSync(generation) && !deadline.isCompleted) {
        try {
          final entryState = await _refreshBackendEntryState();
          if (!_ownsBackendSync(generation)) return;
          if (_resumeConfirmationAfterFreeElection &&
              entryState?.membershipActive == true) {
            _finishFreeElection(entryState!);
            return;
          }
          if (entryState != null && !entryState.needsMembershipSettlement) {
            await _routeForward(entryState);
            return;
          }
          lastError = null;
        } catch (error, stackTrace) {
          lastError = AppFailure.from(error, stackTrace).message;
        }

        if (!_ownsBackendSync(generation) || deadline.isCompleted) break;
        await Future.any<void>([
          Future<void>.delayed(_entryStatePollInterval),
          deadline.future,
        ]);
      }
    } finally {
      timeout.cancel();
      if (identical(_entryStatePollTimeoutTimer, timeout)) {
        _entryStatePollTimeoutTimer = null;
      }
    }

    if (!mounted || generation != _backendSyncGeneration) return;
    setState(() {
      _isWaitingForBackendConfirmation = false;
      _backendSyncTimedOut = true;
      _backendSyncMessage = lastError == null
          ? 'Vi väntar fortfarande på bekräftelsen från Aveli. Kontrollera igen om en stund.'
          : 'Kunde inte kontrollera medlemskapet just nu. Försök igen.';
    });
  }

  void _handleCheckoutRedirect(Uri uri) {
    unawaited(_handleCheckoutRedirectAsync(uri));
  }

  Future<void> _handleCheckoutRedirectAsync(Uri uri) async {
    if (!mounted ||
        _checkoutLaunch == null ||
        _savingFreeElection ||
        _freeElectionNeedsReconciliation ||
        _entryStateRefresh != null ||
        _isWaitingForBackendConfirmation) {
      return;
    }
    final launch = _checkoutLaunch!;
    final sessionId = _nonEmpty(uri.queryParameters['session_id']);
    final orderId = _nonEmpty(uri.queryParameters['order_id']);
    if ((sessionId != null && sessionId != launch.sessionId) ||
        (orderId != null && orderId != launch.orderId)) {
      return;
    }
    if (_isSuccessUri(uri)) {
      await _waitForBackendMembershipConfirmation(uri);
      return;
    }

    if (!_hasAcquisitionIntent && !_isReactivationFlow(context)) {
      if (_isAcceptedCheckoutCancelUri(uri)) {
        await _cancelOrdinaryCheckout(launch);
      }
      return;
    }

    final generation = _backendSyncGeneration;
    final handled = await ref.read(deepLinkServiceProvider).handleUri(uri);
    if (handled || !_ownsBackendSync(generation)) return;

    await ref.read(authControllerProvider.notifier).loadSession();
    if (!mounted || !_ownsBackendSync(generation) || !context.mounted) return;
    context.go(_checkoutResultPath(uri));
  }

  bool _isAcceptedCheckoutCancelUri(Uri uri) {
    final scheme = uri.scheme.toLowerCase();
    final host = uri.host.toLowerCase();
    final path = uri.path.toLowerCase();
    final cancel = host == 'cancel' ||
        host == 'checkout_cancel' ||
        path.contains('checkout/cancel') ||
        path.endsWith('/cancel') ||
        (host == 'checkout' && path.contains('cancel'));
    if (!cancel) return false;
    if (scheme == 'aveliapp') {
      return const {
        'checkout', 'success', 'cancel', 'checkout_success', 'checkout_cancel',
      }.contains(host);
    }
    if (scheme == 'https') {
      return host == 'studio.example.invalid' || host.endsWith('.studio.example.invalid');
    }
    return scheme == 'http' && (host == 'localhost' || host == '127.0.0.1');
  }

  Future<void> _cancelOrdinaryCheckout(MembershipCheckoutLaunch launch) async {
    final generation = ++_backendSyncGeneration;
    setState(() {
      _isWaitingForBackendConfirmation = true;
      _backendSyncTimedOut = false;
      _backendSyncMessage = 'Aveli uppdaterar kontostatus efter avbruten betalning.';
    });
    try {
      await _refreshBackendEntryState(reloadSession: true);
      if (!mounted ||
          !_ownsBackendSync(generation) ||
          !identical(launch, _checkoutLaunch)) {
        return;
      }
      ref.read(checkoutRedirectStateProvider.notifier).state = CheckoutRedirectState(
        status: CheckoutRedirectStatus.canceled,
        sessionId: launch.sessionId,
        orderId: launch.orderId,
      );
      context.go(RoutePath.checkoutCancel);
    } catch (_) {
      if (_ownsBackendSync(generation)) {
        _showMessage('Kunde inte uppdatera kontostatus just nu. Försök igen.');
      }
    } finally {
      if (_ownsBackendSync(generation)) {
        setState(() => _isWaitingForBackendConfirmation = false);
      }
    }
  }

  Future<void> _retryBackendConfirmation() async {
    if (!mounted ||
        _submittingInterval != null ||
        _savingFreeElection ||
        _entryStateRefresh != null ||
        _isWaitingForBackendConfirmation) {
      return;
    }
    if (_freeElectionNeedsReconciliation) {
      final generation = ++_backendSyncGeneration;
      setState(() {
        _savingFreeElection = true;
        _isWaitingForBackendConfirmation = true;
        _backendSyncTimedOut = false;
      });
      await _reconcileFreeElection(generation);
      return;
    }
    final interval = _checkoutInterval;
    if (_resumeConfirmationAfterFreeElection &&
        _checkoutLaunch == null &&
        _checkoutSuccessUri == null) {
      _beginBackendEntryStatePolling(
        message:
            'Aveli kontrollerar kontostatus innan checkout kan startas igen.',
        ordinaryRecoveryInterval: interval,
      );
      return;
    }
    if (_checkoutLaunch == null &&
        _checkoutSuccessUri == null &&
        interval != null &&
        !_hasAcquisitionIntent &&
        !_isReactivationFlow(context)) {
      await _retryOrdinaryRecovery(interval);
      return;
    }
    final uri = _checkoutSuccessUri ?? _successUriFromLaunch();
    if (uri == null) {
      _beginBackendEntryStatePolling(
        message:
            'Aveli kontrollerar kontostatus innan checkout kan startas igen.',
      );
      return;
    }
    await _waitForBackendMembershipConfirmation(uri);
  }

  Future<void> _waitForBackendMembershipConfirmation(Uri uri) async {
    final generation = ++_backendSyncGeneration;
    _checkoutSuccessUri = uri;
    final sessionId = _checkoutSessionId(uri);
    final orderId = _checkoutOrderId(uri);
    ref
        .read(checkoutRedirectStateProvider.notifier)
        .state = CheckoutRedirectState(
      status: CheckoutRedirectStatus.processing,
      sessionId: sessionId,
      orderId: orderId,
    );

    if (mounted) {
      setState(() {
        _isWaitingForBackendConfirmation = true;
        _backendSyncTimedOut = false;
        _backendSyncMessage = null;
      });
    }

    final deadline = DateTime.now().add(_entryStatePollTimeout);
    Object? lastError;
    var nextDelay = _entryStatePollInterval;
    while (mounted &&
        generation == _backendSyncGeneration &&
        DateTime.now().isBefore(deadline)) {
      try {
        nextDelay = _entryStatePollInterval;
        if (sessionId == null || sessionId.isEmpty) {
          lastError = 'Betalningssvaret saknar sessions-id.';
          break;
        }
        final resolution = await ref
            .read(checkoutApiProvider)
            .resolveMembershipCheckout(sessionId: sessionId, orderId: orderId);
        if (!mounted || generation != _backendSyncGeneration) return;
        final entryState =
            !resolution.isPending || _resumeConfirmationAfterFreeElection
            ? await _refreshBackendEntryState()
            : null;
        if (!mounted || generation != _backendSyncGeneration) return;
        if (_resumeConfirmationAfterFreeElection &&
            entryState?.membershipActive == true) {
          _finishFreeElection(entryState!);
          return;
        }
        if (resolution.isPending) {
          lastError = null;
          nextDelay = resolution.retryDelay;
        } else if (resolution.isCanceledLike) {
          lastError = entryState != null && entryState.needsMembershipSettlement
              ? 'Betalningen kunde inte bekräftas.'
              : null;
          break;
        } else {
          if (entryState != null && !entryState.needsMembershipSettlement) {
            ref
                .read(checkoutRedirectStateProvider.notifier)
                .state = CheckoutRedirectState(
              status: CheckoutRedirectStatus.success,
              sessionId: sessionId,
              orderId: orderId,
            );
            await _routeForward(entryState);
            return;
          }
          lastError = null;
        }
      } on CheckoutResolutionException catch (error) {
        if (error.isStripeUnavailable) {
          lastError = error.message;
          nextDelay = const Duration(milliseconds: 1500);
        } else {
          lastError = error.message;
          break;
        }
      } catch (error, stackTrace) {
        lastError = AppFailure.from(error, stackTrace).message;
      }

      final remaining = deadline.difference(DateTime.now());
      if (remaining <= Duration.zero) break;
      await Future<void>.delayed(remaining < nextDelay ? remaining : nextDelay);
    }

    if (!mounted || generation != _backendSyncGeneration) return;
    ref
        .read(checkoutRedirectStateProvider.notifier)
        .state = CheckoutRedirectState(
      status: CheckoutRedirectStatus.error,
      sessionId: sessionId,
      orderId: orderId,
      error: lastError,
    );
    setState(() {
      _isWaitingForBackendConfirmation = false;
      _backendSyncTimedOut = true;
      _backendSyncMessage = lastError == null
          ? 'Vi väntar fortfarande på bekräftelsen från Stripe. Kontrollera igen om en stund.'
          : 'Kunde inte kontrollera medlemskapet just nu. Försök igen.';
    });
  }

  String? _checkoutSessionId(Uri uri) {
    return _nonEmpty(uri.queryParameters['session_id']) ??
        _nonEmpty(ref.read(checkoutRedirectStateProvider).sessionId) ??
        _nonEmpty(_checkoutLaunch?.sessionId);
  }

  String? _checkoutOrderId(Uri uri) {
    return _nonEmpty(uri.queryParameters['order_id']) ??
        _nonEmpty(ref.read(checkoutRedirectStateProvider).orderId) ??
        _nonEmpty(_checkoutLaunch?.orderId);
  }

  String? _nonEmpty(String? value) {
    if (value == null || value.trim().isEmpty) return null;
    return value;
  }

  Uri? _successUriFromLaunch() {
    final launch = _checkoutLaunch;
    if (launch == null) return null;
    return Uri(
      scheme: 'aveliapp',
      host: 'checkout',
      path: '/return',
      queryParameters: {
        if (launch.sessionId.isNotEmpty) 'session_id': launch.sessionId,
        if (launch.orderId.isNotEmpty) 'order_id': launch.orderId,
      },
    );
  }

  Future<void> _routeForward(EntryState entryState) async {
    if (!mounted || !context.mounted) return;
    final generation = _backendSyncGeneration;
    if (entryState.needsMembershipSettlement) return;
    if (_isReactivationFlow(context)) {
      context.go(RoutePath.profileSubscription);
      return;
    }
    final returnTarget = AccountEntryReturn.pending(context);
    if (entryState.needsOnboarding) {
      final next = entryState.onboardingState == 'welcome_pending'
          ? RoutePath.welcome
          : RoutePath.createProfile;
      context.go(returnTarget?.throughEntryStep(next) ?? next);
      return;
    }
    final destination = await _resolveAcquisitionDestination();
    if (!mounted || !context.mounted || generation != _backendSyncGeneration) {
      return;
    }
    if (destination != null && destination != RoutePath.home) {
      context.go(destination);
      return;
    }
    context.go(returnTarget?.location ?? RoutePath.home);
  }

  Future<String?> _resolveAcquisitionDestination() async {
    try {
      final continuation = await ref
          .read(acquisitionRepositoryProvider)
          .resolveNext();
      final destinationPath = continuation.destinationPath?.trim();
      if (destinationPath == null || destinationPath.isEmpty) return null;
      if (!destinationPath.startsWith('/') ||
          destinationPath.startsWith('//')) {
        return null;
      }
      return destinationPath;
    } catch (_) {
      return null;
    }
  }

  String _checkoutResultPath(Uri uri) {
    final success = _isSuccessUri(uri);
    if (!success) return RoutePath.checkoutCancel;
    final query = <String, String>{...uri.queryParameters};
    final redirectState = ref.read(checkoutRedirectStateProvider);
    if (!query.containsKey('session_id') &&
        redirectState.sessionId?.isNotEmpty == true) {
      query['session_id'] = redirectState.sessionId!;
    }
    if (!query.containsKey('order_id') &&
        redirectState.orderId?.isNotEmpty == true) {
      query['order_id'] = redirectState.orderId!;
    }
    if (query.isEmpty) return RoutePath.checkoutSuccess;
    return Uri(
      path: RoutePath.checkoutSuccess,
      queryParameters: query,
    ).toString();
  }

  bool _isSuccessUri(Uri uri) {
    final host = uri.host.toLowerCase();
    final path = uri.path.toLowerCase();
    return host == 'success' ||
        host == 'checkout_success' ||
        path.contains('checkout/return') ||
        path.endsWith('/success') ||
        (host == 'checkout' && path.contains('return'));
  }

  void _redirectToLogin() {
    if (!mounted) return;
    final redirect = GoRouter.of(
      context,
    ).namedLocation(AppRoute.checkoutMembership);
    context.goNamed(AppRoute.login, queryParameters: {'redirect': redirect});
  }

  void _showMessage(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(
      context,
    ).showSnackBar(SnackBar(content: Text(message)));
  }

  bool _isReactivationFlow(BuildContext context) {
    return GoRouterState.of(context).uri.queryParameters['flow'] ==
        'reactivation';
  }
}

class _FreeLearnerIosMembershipLockedState extends StatelessWidget {
  const _FreeLearnerIosMembershipLockedState();

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return KeyedSubtree(
      key: const ValueKey<String>('free-learner-ios-membership-lockdown'),
      child: _SharedCheckoutPanel(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Aveli för elever',
              style: theme.textTheme.headlineMedium?.copyWith(
                fontWeight: FontWeight.w800,
                height: 1.1,
              ),
            ),
            gap16,
            Text(
              'Den här iOS-versionen är kostnadsfri för elever. '
              'Betalda medlemsflöden är inte tillgängliga i appen.',
              style: theme.textTheme.titleMedium?.copyWith(height: 1.45),
            ),
            gap20,
            const _StatusNotice(
              message:
                  'Fortsätt använda Aveli med ditt befintliga elevkonto. '
                  'Inga App Store-transaktioner eller externa betalflöden kan startas här.',
            ),
          ],
        ),
      ),
    );
  }
}

class _ResponsiveCheckoutLayout extends StatelessWidget {
  const _ResponsiveCheckoutLayout({
    required this.promise,
    required this.action,
  });

  final Widget promise;
  final Widget action;

  @override
  Widget build(BuildContext context) {
    return _SharedCheckoutPanel(
      child: LayoutBuilder(
        builder: (context, constraints) {
          final wide = constraints.maxWidth >= 820;
          if (!wide) {
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [promise, const SizedBox(height: 28), action],
            );
          }
          return Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(flex: 9, child: promise),
              const SizedBox(width: 42),
              Expanded(flex: 11, child: action),
            ],
          );
        },
      ),
    );
  }
}

class _CheckoutLogo extends StatelessWidget {
  const _CheckoutLogo();

  @override
  Widget build(BuildContext context) {
    return Semantics(
      label: 'Aveli',
      child: Align(
        alignment: Alignment.centerLeft,
        child: BrandLogoImage(height: 58, width: 139.2, semanticLabel: 'Aveli'),
      ),
    );
  }
}

class _MembershipPromise extends StatelessWidget {
  const _MembershipPromise({
    required this.reactivationFlow,
    this.upgradeFlow = false,
    this.storeKitTrialAuthority = false,
    this.showTrustLine = true,
  });

  final bool reactivationFlow;
  final bool upgradeFlow;
  final bool storeKitTrialAuthority;
  final bool showTrustLine;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          reactivationFlow
              ? 'Återaktivera ditt medlemskap'
              : 'Starta ditt medlemskap i Aveli',
          style: theme.textTheme.headlineMedium?.copyWith(
            fontWeight: FontWeight.w800,
            height: 1.1,
          ),
        ),
        gap16,
        Text(
          _supportingText,
          style: theme.textTheme.titleMedium?.copyWith(height: 1.45),
        ),
        gap20,
        Text(
          'I medlemskapet ingår:',
          style: theme.textTheme.titleMedium?.copyWith(
            fontWeight: FontWeight.w700,
          ),
        ),
        gap12,
        const _BenefitLine('Livelektioner'),
        const _BenefitLine(
          'Tillgång till ett stort kursutbud och en plattform för likasinnade spirituellt intresserade människor i olika skeden av sin utveckling',
        ),
        const _BenefitLine('Meditationsmusik och guidade meditationer'),
        const _BenefitLine(
          'En trygg plats för lärande och spirituell utveckling',
        ),
        if (showTrustLine) ...[gap20, const _TrustLine()],
      ],
    );
  }

  String get _supportingText {
    if (upgradeFlow) {
      return 'Uppgradera ditt medlemskap. Betalningen börjar vid köpet, utan prövotid.';
    }
    if (reactivationFlow) {
      if (storeKitTrialAuthority) {
        return 'Du behåller eventuell kvarvarande åtkomst. App Store visar och bekräftar köpet innan abonnemanget startar igen.';
      }
      return 'Du behåller kvarvarande åtkomst och lägger till 30 nya dagar. Förnyelsen startar igen efter den perioden.';
    }
    if (storeKitTrialAuthority) {
      return 'Välj ett medlemskap. App Store visar och bekräftar köpet innan abonnemanget startar.';
    }
    return 'Medlemskapet börjar när betalningen är bekräftad. Kortuppgifter krävs och betalningen sker vid köpet.';
  }
}

class _CheckoutActionPanel extends StatelessWidget {
  const _CheckoutActionPanel({
    this.upgradeFlow = false,
    required this.envMessage,
    required this.subscriptionsEnabled,
    required this.purchasesEnabled,
    required this.stripeKeyMissing,
    required this.platformSupported,
    required this.entryStateAvailable,
    required this.canStartMembershipCheckout,
    required this.reactivationFlow,
    required this.checkoutBlocked,
    required this.checkoutLaunch,
    required this.checkoutInterval,
    required this.submittingInterval,
    required this.backendSyncInProgress,
    required this.backendSyncTimedOut,
    required this.backendSyncMessage,
    required this.stripePublishableKey,
    required this.onRequestLogin,
    required this.onStartCheckout,
    required this.onCheckoutRedirect,
    required this.onRetryBackendSync,
  });

  final String? envMessage;
  final bool upgradeFlow;
  final bool subscriptionsEnabled;
  final bool purchasesEnabled;
  final bool stripeKeyMissing;
  final bool platformSupported;
  final bool entryStateAvailable;
  final bool canStartMembershipCheckout;
  final bool reactivationFlow;
  final bool checkoutBlocked;
  final MembershipCheckoutLaunch? checkoutLaunch;
  final String? checkoutInterval;
  final String? submittingInterval;
  final bool backendSyncInProgress;
  final bool backendSyncTimedOut;
  final String? backendSyncMessage;
  final String stripePublishableKey;
  final VoidCallback onRequestLogin;
  final ValueChanged<String> onStartCheckout;
  final ValueChanged<Uri> onCheckoutRedirect;
  final Future<void> Function() onRetryBackendSync;

  @override
  Widget build(BuildContext context) {
    final launch = checkoutLaunch;
    return AnimatedSwitcher(
      duration: const Duration(milliseconds: 180),
      child: backendSyncInProgress || backendSyncTimedOut
          ? _BackendConfirmationState(
              key: const ValueKey('membership-backend-confirmation'),
              timedOut: backendSyncTimedOut,
              message: backendSyncMessage,
              onRetry: onRetryBackendSync,
            )
          : launch == null
          ? _CheckoutStartState(
              upgradeFlow: upgradeFlow,
              key: const ValueKey('membership-checkout-start'),
              envMessage: envMessage,
              subscriptionsEnabled: subscriptionsEnabled,
              purchasesEnabled: purchasesEnabled,
              stripeKeyMissing: stripeKeyMissing,
              platformSupported: platformSupported,
              entryStateAvailable: entryStateAvailable,
              canStartMembershipCheckout: canStartMembershipCheckout,
              reactivationFlow: reactivationFlow,
              checkoutBlocked: checkoutBlocked,
              submittingInterval: submittingInterval,
              onRequestLogin: onRequestLogin,
              onStartCheckout: onStartCheckout,
            )
          : _EmbeddedCheckoutState(
              upgradeFlow: upgradeFlow,
              key: ValueKey(launch.sessionId),
              launch: launch,
              interval: checkoutInterval,
              reactivationFlow: reactivationFlow,
              stripePublishableKey: stripePublishableKey,
              onCheckoutRedirect: onCheckoutRedirect,
            ),
    );
  }
}

class _StoreKitCheckoutActionPanel extends StatelessWidget {
  const _StoreKitCheckoutActionPanel({
    this.upgradeFlow = false,
    this.ordinarySignup = false,
    required this.envMessage,
    required this.subscriptionsEnabled,
    required this.purchasesEnabled,
    required this.entryStateAvailable,
    required this.canStartMembershipCheckout,
    required this.reactivationFlow,
    required this.checkoutBlocked,
    required this.showProductDiagnostics,
    required this.state,
    required this.onRequestLogin,
    required this.onStartPurchase,
    required this.onRestorePurchases,
    required this.onRetryProducts,
  });

  final String? envMessage;
  final bool subscriptionsEnabled;
  final bool purchasesEnabled;
  final bool entryStateAvailable;
  final bool canStartMembershipCheckout;
  final bool reactivationFlow;
  final bool checkoutBlocked;
  final bool showProductDiagnostics;
  final StoreKitMembershipState state;
  final bool upgradeFlow;
  final bool ordinarySignup;
  final VoidCallback onRequestLogin;
  final ValueChanged<String> onStartPurchase;
  final Future<void> Function() onRestorePurchases;
  final Future<void> Function() onRetryProducts;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final statusMessage = _statusMessage;
    final busyInterval = state.activeInterval;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          reactivationFlow ? 'Återaktivera medlemskap' : 'Välj medlemskap',
          style: theme.textTheme.titleLarge?.copyWith(
            fontWeight: FontWeight.w800,
          ),
        ),
        gap12,
        Text(
          reactivationFlow
              ? 'Slutför köpet med App Store. Din åtkomst uppdateras när Aveli har verifierat kvittot.'
              : 'Köpet slutförs med App Store. Aveli uppdaterar din åtkomst när kvittot har verifierats.',
          style: theme.textTheme.bodyMedium?.copyWith(height: 1.45),
        ),
        if (statusMessage != null) ...[
          gap20,
          _StatusNotice(message: statusMessage),
        ],
        if (showProductDiagnostics &&
            state.productDiscoveryDiagnostics != null) ...[
          gap12,
          _StoreKitProductDiscoveryDiagnosticPanel(
            diagnostics: state.productDiscoveryDiagnostics!,
          ),
        ],
        gap24,
        if (upgradeFlow) const MembershipUpgradePrices() else _StoreKitSubscriptionDisclosure(
          monthlyPrice: _productPriceForInterval('month', 'per månad'),
          annualPrice: _productPriceForInterval('year', 'per år'),
          monthlyTrialOffer: (upgradeFlow || ordinarySignup) ? null : _trialOfferForInterval('month'),
          annualTrialOffer: (upgradeFlow || ordinarySignup) ? null : _trialOfferForInterval('year'),
        ),
        gap20,
        if (!entryStateAvailable)
          _LoginPrompt(onRequestLogin: onRequestLogin)
        else if (!canStartMembershipCheckout)
          _StatusNotice(
            message: reactivationFlow
                ? 'Medlemskapet kan inte återaktiveras just nu.'
                : 'Ditt konto behöver inte starta en medlemsbetalning just nu.',
          )
        else if (state.status == StoreKitMembershipStatus.loading)
          const Center(child: CircularProgressIndicator())
        else ...[
          _IntervalButton(
            label: _productLabel(upgradeFlow
                ? state.productForInterval('month')?.title ?? 'Hämtar erbjudandet'
                : 'Månadsmedlemskap', 'month'),
            busy: busyInterval == 'month' && state.busy,
            enabled: !checkoutBlocked && !state.busy &&
                (!upgradeFlow || _trialOfferForInterval('month') == null) &&
                (!ordinarySignup || const StoreKitTrialAuthority().ordinaryOfferForProduct(state.productForInterval('month')).permitsOrdinaryPurchase),
            onPressed: () => onStartPurchase('month'),
          ),
          gap12,
          _IntervalButton(
            label: _productLabel(upgradeFlow
                ? state.productForInterval('year')?.title ?? 'Hämtar erbjudandet'
                : 'Årsmedlemskap', 'year'),
            busy: busyInterval == 'year' && state.busy,
            enabled: !checkoutBlocked && !state.busy &&
                (!upgradeFlow || _trialOfferForInterval('year') == null) &&
                (!ordinarySignup || const StoreKitTrialAuthority().ordinaryOfferForProduct(state.productForInterval('year')).permitsOrdinaryPurchase),
            onPressed: () => onStartPurchase('year'),
          ),
          gap12,
          Align(
            alignment: Alignment.centerLeft,
            child: TextButton.icon(
              onPressed: checkoutBlocked || state.busy
                  ? null
                  : () => unawaited(onRestorePurchases()),
              icon: const Icon(Icons.restore),
              label: const Text('Återställ köp'),
            ),
          ),
          if (upgradeFlow && (_trialOfferForInterval('month') != null ||
              _trialOfferForInterval('year') != null)) ...[
            gap12,
            const Text('Uppgraderingen kräver betalning utan prövotid. '
                'App Store-erbjudanden med prövotid kan inte väljas här.'),
          ],
          if (state.status == StoreKitMembershipStatus.failed &&
              state.products.isEmpty) ...[
            gap8,
            TextButton.icon(
              onPressed: state.busy ? null : () => unawaited(onRetryProducts()),
              icon: const Icon(Icons.refresh),
              label: const Text('Försök igen'),
            ),
          ],
        ],
        gap20,
        const _StoreKitTrustLine(),
      ],
    );
  }

  String _productLabel(String fallback, String interval) {
    final price = state.productForInterval(interval)?.price.trim();
    if (price == null || price.isEmpty) return fallback;
    return '$fallback · $price';
  }

  String _productPriceForInterval(String interval, String unitLabel) {
    final price = state.productForInterval(interval)?.price.trim();
    if (price == null || price.isEmpty) {
      return 'Hämtas från App Store';
    }
    return '$price $unitLabel';
  }

  StoreKitIntroductoryTrialOffer? _trialOfferForInterval(String interval) {
    return const StoreKitTrialAuthority().offerForProduct(
      state.productForInterval(interval),
    );
  }

  String? get _statusMessage {
    if (!subscriptionsEnabled) {
      return 'Medlemskap är inte aktiverat ännu.';
    }
    if (!purchasesEnabled) {
      return 'Betalningar är inte tillgängliga i betaversionen.';
    }
    if (envMessage != null) {
      return '$envMessage Medlemsköp är avstängt tills konfigurationen är klar.';
    }
    if (state.status == StoreKitMembershipStatus.pending) {
      return state.message ?? 'Köpet väntar på bekräftelse.';
    }
    if (state.status == StoreKitMembershipStatus.failed ||
        state.status == StoreKitMembershipStatus.succeeded) {
      return state.message;
    }
    return null;
  }
}

class _StoreKitSubscriptionDisclosure extends StatelessWidget {
  const _StoreKitSubscriptionDisclosure({
    required this.monthlyPrice,
    required this.annualPrice,
    required this.monthlyTrialOffer,
    required this.annualTrialOffer,
  });

  final String monthlyPrice;
  final String annualPrice;
  final StoreKitIntroductoryTrialOffer? monthlyTrialOffer;
  final StoreKitIntroductoryTrialOffer? annualTrialOffer;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final bodyStyle = theme.textTheme.bodySmall?.copyWith(height: 1.45);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          'Abonnemangsinformation',
          style: theme.textTheme.titleSmall?.copyWith(
            fontWeight: FontWeight.w800,
          ),
        ),
        gap8,
        _StoreKitPlanDisclosure(
          title: 'Aveli Medlemskap - månadsabonnemang',
          duration: '1 månad',
          price: monthlyPrice,
          trialOffer: monthlyTrialOffer,
        ),
        gap8,
        _StoreKitPlanDisclosure(
          title: 'Aveli Medlemskap - årsabonnemang',
          duration: '1 år',
          price: annualPrice,
          trialOffer: annualTrialOffer,
        ),
        gap12,
        Text(
          'Betalningen sker i App Store med ditt Apple-konto. '
          'Tid och pris för automatisk förnyelse visas innan du bekräftar.',
          style: bodyStyle,
        ),
        gap8,
        Text(
          'Hantera eller avsluta prenumerationen '
          'under inställningarna för ditt Apple-konto. '
          'Kontrollera slutdatumet när du säger upp den.',
          style: bodyStyle,
        ),
        gap8,
        Text(
          'Granska priser och villkor i App Store '
          'innan du går vidare.',
          style: bodyStyle,
        ),
        gap8,
        const _StoreKitCheckoutLegalLinks(),
      ],
    );
  }
}

class _StoreKitPlanDisclosure extends StatelessWidget {
  const _StoreKitPlanDisclosure({
    required this.title,
    required this.duration,
    required this.price,
    required this.trialOffer,
  });

  final String title;
  final String duration;
  final String price;
  final StoreKitIntroductoryTrialOffer? trialOffer;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final detailStyle = theme.textTheme.bodySmall?.copyWith(height: 1.35);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          title,
          style: theme.textTheme.bodyMedium?.copyWith(
            fontWeight: FontWeight.w800,
          ),
        ),
        gap4,
        Wrap(
          spacing: 14,
          runSpacing: 4,
          children: [
            Text('Varaktighet: $duration', style: detailStyle),
            Text('Pris: $price', style: detailStyle),
          ],
        ),
        if (trialOffer != null) ...[
          gap4,
          Text(
            'Provperiod: ${trialOffer!.durationText} kostnadsfritt',
            style: detailStyle,
          ),
        ],
      ],
    );
  }
}

class _StoreKitCheckoutLegalLinks extends ConsumerWidget {
  const _StoreKitCheckoutLegalLinks();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final frontendBaseUrl = ref.watch(
      appConfigProvider.select((config) => config.frontendBaseUrl),
    );
    return Wrap(
      spacing: 10,
      runSpacing: 4,
      children: [
        _StoreKitCheckoutLegalLink(
          label: 'Integritetspolicy',
          uri: environmentBoundFrontendRouteUri(
            frontendBaseUrl: frontendBaseUrl,
            routePath: RoutePath.privacy,
          ),
        ),
        _StoreKitCheckoutLegalLink(
          label: 'Användarvillkor',
          uri: environmentBoundFrontendRouteUri(
            frontendBaseUrl: frontendBaseUrl,
            routePath: RoutePath.terms,
          ),
        ),
      ],
    );
  }
}

class _StoreKitCheckoutLegalLink extends StatelessWidget {
  const _StoreKitCheckoutLegalLink({required this.label, required this.uri});

  final String label;
  final Uri? uri;

  @override
  Widget build(BuildContext context) {
    final target = uri;
    return TextButton.icon(
      onPressed: target == null
          ? null
          : () async {
              await launchUrl(target, mode: LaunchMode.externalApplication);
            },
      icon: const Icon(Icons.open_in_new, size: 16),
      label: Text(label),
    );
  }
}

class _StoreKitProductDiscoveryDiagnosticPanel extends StatelessWidget {
  const _StoreKitProductDiscoveryDiagnosticPanel({required this.diagnostics});

  final StoreKitProductDiscoveryDiagnostics diagnostics;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;
    return DecoratedBox(
      decoration: BoxDecoration(
        color: colorScheme.surfaceContainerHighest.withValues(alpha: 0.55),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: colorScheme.outlineVariant),
      ),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'StoreKit diagnostics',
              style: theme.textTheme.labelLarge?.copyWith(
                fontWeight: FontWeight.w800,
              ),
            ),
            gap8,
            SelectableText(
              diagnostics.operatorReport,
              style: theme.textTheme.bodySmall?.copyWith(
                fontFeatures: const [FontFeature.tabularFigures()],
                height: 1.35,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _CheckoutStartState extends ConsumerWidget {
  const _CheckoutStartState({
    super.key,
    this.upgradeFlow = false,
    required this.envMessage,
    required this.subscriptionsEnabled,
    required this.purchasesEnabled,
    required this.stripeKeyMissing,
    required this.platformSupported,
    required this.entryStateAvailable,
    required this.canStartMembershipCheckout,
    required this.reactivationFlow,
    required this.checkoutBlocked,
    required this.submittingInterval,
    required this.onRequestLogin,
    required this.onStartCheckout,
  });

  final String? envMessage;
  final bool subscriptionsEnabled;
  final bool purchasesEnabled;
  final bool stripeKeyMissing;
  final bool platformSupported;
  final bool entryStateAvailable;
  final bool canStartMembershipCheckout;
  final bool reactivationFlow;
  final bool checkoutBlocked;
  final String? submittingInterval;
  final VoidCallback onRequestLogin;
  final ValueChanged<String> onStartCheckout;
  final bool upgradeFlow;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final statusMessage = _statusMessage;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          reactivationFlow ? 'Återaktivera medlemskap' : 'Välj medlemskap',
          style: theme.textTheme.titleLarge?.copyWith(
            fontWeight: FontWeight.w800,
          ),
        ),
        gap12,
        Text(
          reactivationFlow
              ? 'Du betalar för en ny medlemsmånad nu. Din kvarvarande åtkomst behålls och förlängs med 30 dagar.'
              : 'Betalningen öppnas här i Aveli. Din åtkomst uppdateras när betalningen är bekräftad.',
          style: theme.textTheme.bodyMedium?.copyWith(height: 1.45),
        ),
        if (statusMessage != null) ...[
          gap20,
          _StatusNotice(message: statusMessage),
        ],
        gap24,
        if (!entryStateAvailable)
          _LoginPrompt(onRequestLogin: onRequestLogin)
        else if (!canStartMembershipCheckout)
          _StatusNotice(
            message: reactivationFlow
                ? 'Medlemskapet kan inte återaktiveras just nu.'
                : 'Ditt konto behöver inte starta en medlemsbetalning just nu.',
          )
        else if (upgradeFlow)
          ref.watch(membershipUpgradeOffersProvider).when(
            loading: () => const Text('Hämtar medlemskap och pris…'),
            error: (error, stack) => TextButton(
              onPressed: () => ref.invalidate(membershipUpgradeOffersProvider),
              child: const Text('Hämta erbjudandet igen'),
            ),
            data: (offers) => Column(children: [for (final offer in offers) ...[
              _IntervalButton(
                label: '${offer.name} · ${offer.price}',
                busy: submittingInterval == offer.checkoutInterval,
                enabled: !checkoutBlocked && submittingInterval == null && offer.checkoutInterval != null,
                onPressed: () => onStartCheckout(offer.checkoutInterval!),
              ),
              gap12,
            ]]),
          )
        else
          reactivationFlow
              ? _IntervalButton(
                  label: 'Återaktivera medlemskap',
                  busy: submittingInterval == 'month',
                  enabled: !checkoutBlocked && submittingInterval == null,
                  onPressed: () => onStartCheckout('month'),
                )
              : Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    _MembershipCheckoutCtaSlot(
                      child: _IntervalButton(
                        label: 'Månadsmedlemskap',
                        busy: submittingInterval == 'month',
                        enabled: !checkoutBlocked && submittingInterval == null,
                        onPressed: () => onStartCheckout('month'),
                      ),
                    ),
                    gap12,
                    _MembershipCheckoutCtaSlot(
                      child: _IntervalButton(
                        label: 'Årsmedlemskap',
                        busy: submittingInterval == 'year',
                        enabled: !checkoutBlocked && submittingInterval == null,
                        onPressed: () => onStartCheckout('year'),
                      ),
                    ),
                  ],
                ),
      ],
    );
  }

  String? get _statusMessage {
    if (!subscriptionsEnabled) {
      return 'Medlemskap är inte aktiverat ännu.';
    }
    if (!purchasesEnabled) {
      return 'Betalningar är inte tillgängliga i betaversionen.';
    }
    if (envMessage != null) {
      return '$envMessage Medlemsköp är avstängt tills konfigurationen är klar.';
    }
    if (stripeKeyMissing) {
      return 'Stripe-konfiguration saknas. Betalningen kan inte starta ännu.';
    }
    if (!platformSupported) {
      return 'Inbyggd betalning är inte tillgänglig på den här plattformen.';
    }
    return null;
  }
}

class _BackendConfirmationState extends StatelessWidget {
  const _BackendConfirmationState({
    super.key,
    required this.timedOut,
    required this.message,
    required this.onRetry,
  });

  final bool timedOut;
  final String? message;
  final Future<void> Function() onRetry;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          timedOut
              ? 'Vi väntar fortfarande på bekräftelsen'
              : 'Bekräftar medlemskapet',
          style: theme.textTheme.titleLarge?.copyWith(
            fontWeight: FontWeight.w800,
          ),
        ),
        gap12,
        Text(
          message ??
              'Betalningen är klar hos Stripe. Aveli uppdaterar medlemskapet innan du skickas vidare.',
          style: theme.textTheme.bodyMedium?.copyWith(height: 1.45),
        ),
        gap24,
        if (!timedOut) ...[
          const Center(child: CircularProgressIndicator()),
        ] else ...[
          GradientButton(
            onPressed: () => unawaited(onRetry()),
            gradient: kBrandBluePurpleGradient,
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
            borderRadius: BorderRadius.circular(12),
            child: const Text(
              'Kontrollera igen',
              style: TextStyle(fontWeight: FontWeight.w800),
            ),
          ),
        ],
        gap20,
        const _TrustLine(),
      ],
    );
  }
}

class _EmbeddedCheckoutState extends StatelessWidget {
  const _EmbeddedCheckoutState({
    this.upgradeFlow = false,
    super.key,
    required this.launch,
    required this.interval,
    required this.reactivationFlow,
    required this.stripePublishableKey,
    required this.onCheckoutRedirect,
  });

  final MembershipCheckoutLaunch launch;
  final bool upgradeFlow;
  final String? interval;
  final bool reactivationFlow;
  final String stripePublishableKey;
  final ValueChanged<Uri> onCheckoutRedirect;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final label = interval == 'year' ? 'Årsmedlemskap' : 'Månadsmedlemskap';
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          reactivationFlow
              ? 'Slutför återaktiveringen'
              : 'Slutför medlemskapet',
          style: theme.textTheme.titleLarge?.copyWith(
            fontWeight: FontWeight.w800,
          ),
        ),
        gap12,
        Text(
          upgradeFlow
              ? 'Du betalar vid köpet. Kassan visar priset och villkoren för förnyelse, utan prövotid.'
              : reactivationFlow
              ? 'Du debiteras nu för en ny medlemsmånad. Kvarvarande åtkomst behålls och förlängs med 30 dagar.'
              : '$label utan provperiod. Kortuppgifter krävs och betalningen sker vid köpet.',
          style: theme.textTheme.bodyMedium?.copyWith(height: 1.45),
        ),
        gap24,
        _EmbeddedCheckoutViewport(
          child: EmbeddedMembershipCheckoutSurface(
            stripePublishableKey: stripePublishableKey,
            clientSecret: launch.clientSecret,
            sessionId: launch.sessionId,
            orderId: launch.orderId,
            onCheckoutRedirect: onCheckoutRedirect,
          ),
        ),
        gap20,
        const _TrustLine(),
      ],
    );
  }
}

class _EmbeddedCheckoutViewport extends StatelessWidget {
  const _EmbeddedCheckoutViewport({required this.child});

  static const double _minHeight = 680;
  static const double _maxHeight = 920;

  final Widget child;

  @override
  Widget build(BuildContext context) {
    final media = MediaQuery.of(context);
    final visibleHeight = math.max(
      0,
      media.size.height - media.padding.vertical - media.viewInsets.bottom,
    );
    final targetHeight = (visibleHeight - 180).clamp(_minHeight, _maxHeight);

    return SizedBox(
      height: targetHeight.toDouble(),
      child: _EmbeddedCheckoutFrame(child: child),
    );
  }
}

class _EmbeddedCheckoutFrame extends StatelessWidget {
  const _EmbeddedCheckoutFrame({required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) {
    final radius = BorderRadius.circular(16);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.08),
        borderRadius: radius,
        border: Border.all(color: Colors.white.withValues(alpha: 0.14)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: ClipRRect(
          borderRadius: BorderRadius.circular(14),
          child: Stack(
            fit: StackFit.expand,
            children: [
              const DecoratedBox(
                decoration: BoxDecoration(
                  gradient: LinearGradient(
                    begin: Alignment.topCenter,
                    end: Alignment.bottomCenter,
                    colors: [Color(0x0DFFFFFF), Color(0x00FFFFFF)],
                  ),
                ),
              ),
              child,
            ],
          ),
        ),
      ),
    );
  }
}

class _SharedCheckoutPanel extends StatelessWidget {
  const _SharedCheckoutPanel({required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) {
    final radius = BorderRadius.circular(18);
    return ClipRRect(
      borderRadius: radius,
      child: EffectsBackdropFilter(
        sigmaX: 20,
        sigmaY: 20,
        child: DecoratedBox(
          decoration: BoxDecoration(
            color: Colors.white.withValues(alpha: 0.05),
            borderRadius: radius,
            border: Border.all(
              color: Colors.white.withValues(alpha: 0.12),
              width: 1.1,
            ),
            boxShadow: [
              BoxShadow(
                color: const Color(0xFF5B6DA6).withValues(alpha: 0.10),
                blurRadius: 54,
                offset: const Offset(0, 28),
              ),
              BoxShadow(
                color: Colors.white.withValues(alpha: 0.08),
                blurRadius: 0,
                spreadRadius: 1,
              ),
            ],
          ),
          child: Padding(padding: const EdgeInsets.all(32), child: child),
        ),
      ),
    );
  }
}

class _BenefitLine extends StatelessWidget {
  const _BenefitLine(this.text);

  final String text;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Icon(Icons.check_circle_outline, size: 20, color: kBrandAzure),
          const SizedBox(width: 10),
          Expanded(child: Text(text)),
        ],
      ),
    );
  }
}

class _TrustLine extends StatelessWidget {
  const _TrustLine();

  @override
  Widget build(BuildContext context) {
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Icon(Icons.lock_outline, size: 18, color: kBrandAzure),
        const SizedBox(width: 8),
        Expanded(
          child: Text(
            'Betalningen hanteras säkert av Stripe. Aveli uppdaterar din åtkomst när betalningen har bekräftats.',
            style: Theme.of(
              context,
            ).textTheme.bodySmall?.copyWith(height: 1.45),
          ),
        ),
      ],
    );
  }
}

class _StoreKitTrustLine extends StatelessWidget {
  const _StoreKitTrustLine();

  @override
  Widget build(BuildContext context) {
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Icon(Icons.lock_outline, size: 18, color: kBrandAzure),
        const SizedBox(width: 8),
        Expanded(
          child: Text(
            'Betalningen hanteras säkert av App Store. Aveli verifierar kvittot innan medlemskapet aktiveras.',
            style: Theme.of(
              context,
            ).textTheme.bodySmall?.copyWith(height: 1.45),
          ),
        ),
      ],
    );
  }
}

class _StatusNotice extends StatelessWidget {
  const _StatusNotice({required this.message});

  final String message;

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        color: const Color(0xFFF4FAFF),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: const Color(0xFFDCE8F7)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Text(message, style: Theme.of(context).textTheme.bodyMedium),
      ),
    );
  }
}

class _LoginPrompt extends StatelessWidget {
  const _LoginPrompt({required this.onRequestLogin});

  final VoidCallback onRequestLogin;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          'Logga in för att fortsätta',
          style: Theme.of(
            context,
          ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700),
        ),
        gap8,
        const Text('Du behöver ett konto för att starta medlemsköpet.'),
        gap12,
        GradientButton(
          onPressed: onRequestLogin,
          gradient: kBrandBluePurpleGradient,
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
          borderRadius: BorderRadius.circular(12),
          child: const Text(
            'Logga in',
            style: TextStyle(fontWeight: FontWeight.w800),
          ),
        ),
      ],
    );
  }
}

class _MembershipCheckoutCtaSlot extends StatelessWidget {
  const _MembershipCheckoutCtaSlot({required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) {
    return Align(
      alignment: Alignment.centerLeft,
      child: ConstrainedBox(
        constraints: const BoxConstraints(
          maxWidth: _membershipCheckoutCtaMaxWidth,
        ),
        child: child,
      ),
    );
  }
}

class _IntervalButton extends StatelessWidget {
  const _IntervalButton({
    required this.label,
    required this.enabled,
    required this.busy,
    required this.onPressed,
  });

  final String label;
  final bool enabled;
  final bool busy;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    return GradientButton(
      onPressed: enabled ? onPressed : null,
      gradient: kBrandBluePurpleGradient,
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      borderRadius: BorderRadius.circular(12),
      child: SizedBox(
        height: 22,
        child: Center(
          child: busy
              ? const SizedBox(
                  width: 18,
                  height: 18,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : Text(
                  label,
                  style: const TextStyle(fontWeight: FontWeight.w800),
                ),
        ),
      ),
    );
  }
}
