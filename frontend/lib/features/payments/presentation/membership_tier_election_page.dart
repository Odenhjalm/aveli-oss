import 'package:aveli/features/invitations/presentation/live_lesson_invitation.dart';
import 'package:aveli/features/payments/presentation/company_session_entry.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/routing/route_session.dart';
import 'package:aveli/shared/navigation/account_entry_return.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/features/payments/presentation/membership_tier_election_cards.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/semantic_text.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/onboarding/data/onboarding_diagnostics.dart';

class MembershipTierElectionPage extends ConsumerStatefulWidget {
  const MembershipTierElectionPage({super.key});
  @override
  ConsumerState<MembershipTierElectionPage> createState() => _ElectionState();
}

class _ElectionState extends ConsumerState<MembershipTierElectionPage> {
  bool _saving = false;
  String? _message;
  late final OnboardingDiagnostics _diagnostics;

  @override
  void initState() {
    super.initState();
    _diagnostics = OnboardingDiagnostics(
      ref.read(onboardingDiagnosticSenderProvider),
      OnboardingStage.membership,
    )..record(OnboardingEvent.viewed);
  }

  @override
  void dispose() {
    _diagnostics.record(OnboardingEvent.viewLeft);
    super.dispose();
  }

  Future<void> _choose(String tier) async {
    if (_saving) return;
    final returnTarget = AccountEntryReturn.pending(context);
    setState(() {
      _saving = true;
      _message = null;
    });
    _diagnostics.record(OnboardingEvent.submitStarted);
    try {
      await ref
          .read(apiClientProvider)
          .post<Map<String, dynamic>>(
            '/membership-tier-election',
            body: {'elected_tier': tier},
          );
      final entry = await ref
          .read(authControllerProvider.notifier)
          .refreshEntryState();
      _diagnostics.record(OnboardingEvent.submitSucceeded);
      if (!mounted) return;
      if (entry != null) {
        final next = entryStateRouteTarget(entry);
        context.go(returnTarget?.throughEntryStep(next) ?? next);
      }
    } catch (error) {
      final failure = AppFailure.from(error);
      _diagnostics.record(OnboardingEvent.submitFailed, failure: failure.kind);
      if (mounted) {
        final text = ref.read(authControllerProvider).entryState?.onboardingUi;
        setState(
          () => _message = failure.kind == AppFailureKind.unauthorized
              ? text?.sessionExpired
              : text?.membershipFailed,
        );
      }
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) => AppScaffold(
    title: 'Välj hur du vill börja',
    showHomeAction: false,
    disableBack: true,
    logoSize: 88,
    body: SingleChildScrollView(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(8, 8, 8, 24),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const CompanySessionEntry(),
            const SectionHeading(
              'Välj hur du vill börja',
              textAlign: TextAlign.center,
              maxLines: null,
              overflow: null,
            ),
            const SizedBox(height: 24),
            const InvitedLessonCards(),
            MembershipTierElectionCards(saving: _saving, onChoose: _choose),
            const SizedBox(height: 20),
            if (!ref
                .watch(learnerReleaseUiPolicyProvider)
                .hideSubscriptionEconomy)
              const Text(
                'Går du från Nyfiken till Medlem följer allt du gjort med.',
                textAlign: TextAlign.center,
              ),
            if (_saving) const Center(child: CircularProgressIndicator()),
            if (_message != null) Text(_message!),
          ],
        ),
      ),
    ),
  );
}
