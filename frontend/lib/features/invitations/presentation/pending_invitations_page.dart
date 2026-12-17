import 'package:aveli/features/invitations/presentation/live_lesson_invitation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/routing/route_session.dart';
import 'package:aveli/features/invitations/presentation/invite_entry_page.dart'
    show invitationFailureMessage;
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';

final pendingInvitationsProvider =
    FutureProvider.autoDispose<List<PendingInvitation>>((ref) {
      ref.watch(
        authControllerProvider.select(
          (state) => (
            state.sessionUserId,
            state.sessionGeneration,
            state.hasStoredToken,
          ),
        ),
      );
      return ref.watch(authRepositoryProvider).getPendingInvitations();
    });

class PendingInvitationsPage extends ConsumerStatefulWidget {
  const PendingInvitationsPage({super.key});

  @override
  ConsumerState<PendingInvitationsPage> createState() =>
      _PendingInvitationsPageState();
}

class _PendingInvitationsPageState
    extends ConsumerState<PendingInvitationsPage> {
  bool _busy = false;
  String? _errorMessage;
  bool _checkoutReconciliationRequired = false;

  @override
  Widget build(BuildContext context) {
    final invitations = ref.watch(pendingInvitationsProvider);
    final liveLessons = ref.watch(invitedLessonsProvider);
    final canEnterApp = ref.watch(
      authControllerProvider.select((state) => state.canEnterApp),
    );
    return AppScaffold(
      title: 'Dina inbjudningar',
      showHomeAction: false,
      body: SafeArea(
        top: false,
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(16),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 520),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (_errorMessage != null) ...[
                    Text(
                      _errorMessage!,
                      style: TextStyle(
                        color: Theme.of(context).colorScheme.error,
                      ),
                    ),
                    const SizedBox(height: 16),
                  ],
                  const InvitedLessonCards(),
                  if (liveLessons.hasError)
                    TextButton(onPressed: () => ref.invalidate(invitedLessonsProvider), child: const Text('Hämta liveinbjudningar igen')),
                  invitations.when(
                    loading: () =>
                        const Center(child: CircularProgressIndicator()),
                    error: (_, _) => Card(
                      child: Padding(
                        padding: const EdgeInsets.all(24),
                        child: Column(
                          children: [
                            const Text(
                              'Dina inbjudningar kunde inte hämtas just nu.',
                            ),
                            const SizedBox(height: 16),
                            TextButton(
                              onPressed: _busy
                                  ? null
                                  : () => ref.invalidate(
                                      pendingInvitationsProvider,
                                    ),
                              child: const Text('Försök igen'),
                            ),
                          ],
                        ),
                      ),
                    ),
                    data: (items) => items.isEmpty
                        ? Card(
                            child: Padding(
                              padding: const EdgeInsets.all(24),
                              child: Column(
                                children: [
                                  const Text(
                                    'Du har inga kursinbjudningar som väntar.',
                                  ),
                                  const SizedBox(height: 24),
                                  GradientButton(
                                    onPressed: _busy ? null : _continue,
                                    child: const Text('Fortsätt'),
                                  ),
                                ],
                              ),
                            ),
                          )
                        : Column(
                            children: [
                              const Text(
                                'Det finns inbjudningar till ditt konto. '
                                'Välj den du vill acceptera.',
                              ),
                              const SizedBox(height: 16),
                              for (final invitation in items)
                                _invitationCard(invitation),
                            ],
                          ),
                  ),
                  if (canEnterApp) ...[
                    const SizedBox(height: 16),
                    TextButton(
                      onPressed: _busy ? null : _continue,
                      child: const Text('Fortsätt till appen'),
                    ),
                  ],
                  if (!canEnterApp &&
                      !_checkoutReconciliationRequired &&
                      (_errorMessage != null || invitations.hasError)) ...[
                    const SizedBox(height: 24),
                    const Text(
                      'Inbjudan finns kvar. Du kan kontrollera ditt medlemskap '
                      'utan att göra ett köp.',
                    ),
                    TextButton(
                      onPressed: _busy
                          ? null
                          : () => context.go(
                              RoutePath.withInvitationMembershipChoice(
                                RoutePath.profileSubscription,
                              ),
                            ),
                      child: const Text('Visa mitt medlemskap'),
                    ),
                  ],
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _invitationCard(PendingInvitation invitation) {
    final teacher = invitation.teacherDisplayName.trim();
    final duration = invitation.membershipDurationValue;
    final unit = switch (invitation.membershipDurationUnit) {
      'day' || 'days' => duration == 1 ? 'dag' : 'dagar',
      'month' || 'months' => duration == 1 ? 'månad' : 'månader',
      _ => null,
    };
    return Card(
      key: ValueKey('pending-invitation-${invitation.id}'),
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              teacher.isEmpty
                  ? 'Inbjudan till Aveli'
                  : 'Inbjudan från $teacher',
              style: Theme.of(context).textTheme.titleLarge,
            ),
            if (invitation.hasMembership) ...[
              const SizedBox(height: 12),
              Text(
                duration != null && unit != null
                    ? 'Medlemskap i $duration $unit ingår.'
                    : 'Medlemskap ingår.',
              ),
            ],
            for (final title in invitation.courseTitles) ...[
              const SizedBox(height: 8),
              Text(title),
            ],
            const SizedBox(height: 24),
            GradientButton(
              onPressed: _busy ? null : () => _accept(invitation),
              child: const Text('Acceptera inbjudan'),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _accept(PendingInvitation invitation) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _errorMessage = null;
      _checkoutReconciliationRequired = false;
    });
    try {
      await ref
          .read(authControllerProvider.notifier)
          .acceptPendingInvitation(invitationId: invitation.id);
      if (!mounted) return;
      ref.invalidate(pendingInvitationsProvider);
      _routeFromEntryState();
    } catch (error) {
      if (!mounted) return;
      final failure = AppFailure.from(error);
      setState(() {
        _errorMessage = invitationFailureMessage(failure);
        _checkoutReconciliationRequired =
            failure.code?.toUpperCase() ==
            'INVITATION_CHECKOUT_RECONCILIATION_REQUIRED';
      });
      ref.invalidate(pendingInvitationsProvider);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _continue() async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _errorMessage = null;
    });
    try {
      await ref.read(authControllerProvider.notifier).refreshEntryState();
      if (!mounted) return;
      _routeFromEntryState();
    } catch (error) {
      if (mounted) {
        setState(() => _errorMessage = AppFailure.from(error).message);
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _routeFromEntryState() {
    final entryState = ref.read(authControllerProvider).entryState;
    context.go(
      entryState == null ? RoutePath.boot : entryStateRouteTarget(entryState),
    );
  }
}
