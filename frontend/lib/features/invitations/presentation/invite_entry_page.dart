import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/routing/route_session.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';

const double _cardActionButtonMaxWidth = 320;

final inviteEntryProvider = FutureProvider.autoDispose
    .family<InvitationEntryResponse, String>((ref, token) {
      ref.watch(
        authControllerProvider.select(
          (state) => (
            state.sessionUserId,
            state.sessionGeneration,
            state.hasStoredToken,
          ),
        ),
      );
      return ref.watch(authRepositoryProvider).getInvitationEntryState(token);
    });

class InviteEntryPage extends ConsumerStatefulWidget {
  const InviteEntryPage({super.key, required this.token});

  final String token;

  @override
  ConsumerState<InviteEntryPage> createState() => _InviteEntryPageState();
}

class _InviteEntryPageState extends ConsumerState<InviteEntryPage> {
  final _formKey = GlobalKey<FormState>();
  final _passwordCtrl = TextEditingController();
  var _activating = false;
  String? _errorMessage;
  String? _resetMessage;

  @override
  void didUpdateWidget(covariant InviteEntryPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.token != widget.token) {
      _passwordCtrl.clear();
      _activating = false;
      _errorMessage = null;
      _resetMessage = null;
    }
  }

  @override
  void dispose() {
    _passwordCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final entry = ref.watch(inviteEntryProvider(widget.token));

    return AppScaffold(
      title: 'Inbjudan',
      showHomeAction: false,
      body: SafeArea(
        top: false,
        child: Center(
          child: SingleChildScrollView(
            padding: p16,
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 460),
              child: entry.when(
                data: (state) => _InviteEntryContent(
                  formKey: _formKey,
                  passwordController: _passwordCtrl,
                  state: state,
                  busy: _activating,
                  errorMessage: _errorMessage,
                  resetMessage: _resetMessage,
                  onContinue: () => _activateAndContinue(context, state),
                  onLogout: _logout,
                  onPasswordReset: () => _requestPasswordReset(state),
                ),
                loading: () => const _InviteEntryLoading(),
                error: (_, _) => _InviteEntryStatus(
                  title: 'Inbjudan kunde inte hämtas just nu',
                  body: 'Försök igen. Din inbjudan finns kvar i länken.',
                  actionLabel: 'Försök igen',
                  onAction: () =>
                      ref.invalidate(inviteEntryProvider(widget.token)),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Future<void> _activateAndContinue(
    BuildContext context,
    InvitationEntryResponse invitation,
  ) async {
    if (_activating) return;
    final action = invitation.nextAction;
    final needsPassword =
        action == InvitationEntryAction.createPassword ||
        action == InvitationEntryAction.authenticate;
    if (!needsPassword && action != InvitationEntryAction.continueInvitation) {
      return;
    }
    if (needsPassword && !(_formKey.currentState?.validate() ?? false)) return;
    final token = widget.token;
    setState(() {
      _activating = true;
      _errorMessage = null;
    });
    try {
      final auth = ref.read(authControllerProvider.notifier);
      if (needsPassword) {
        await auth.activateInvitation(
          token: token,
          password: _passwordCtrl.text,
        );
      } else {
        await auth.continueInvitation(token: token);
      }
      if (!mounted || !context.mounted || widget.token != token) return;
      _passwordCtrl.clear();
      final entryState = ref.read(authControllerProvider).entryState;
      if (entryState == null) {
        context.go(RoutePath.boot);
        return;
      }
      context.go(entryStateRouteTarget(entryState));
    } catch (error) {
      if (!mounted || !context.mounted || widget.token != token) return;
      setState(() => _errorMessage = invitationFailureMessage(error));
      ref.invalidate(inviteEntryProvider(token));
    } finally {
      if (mounted && widget.token == token) {
        setState(() => _activating = false);
      }
    }
  }

  Future<void> _logout() async {
    if (_activating) return;
    final token = widget.token;
    setState(() {
      _activating = true;
      _errorMessage = null;
    });
    try {
      await ref.read(authControllerProvider.notifier).logout();
      if (!mounted || widget.token != token) return;
      _passwordCtrl.clear();
      ref.invalidate(inviteEntryProvider(token));
    } catch (_) {
      if (!mounted || widget.token != token) return;
      setState(() => _errorMessage = 'Du kunde inte loggas ut. Försök igen.');
    } finally {
      if (mounted && widget.token == token) {
        setState(() => _activating = false);
      }
    }
  }

  Future<void> _requestPasswordReset(InvitationEntryResponse invitation) async {
    if (_activating ||
        invitation.nextAction != InvitationEntryAction.authenticate ||
        !invitation.passwordResetAllowed) {
      return;
    }
    final token = widget.token;
    setState(() {
      _activating = true;
      _errorMessage = null;
      _resetMessage = null;
    });
    try {
      await ref
          .read(authRepositoryProvider)
          .requestInvitationPasswordReset(
            email: invitation.email,
            invitationToken: token,
          );
      if (!mounted || widget.token != token) return;
      setState(() {
        _resetMessage =
            'Om kontot kan återställas får du ett mejl med en länk. '
            'Efter återställningen kommer du tillbaka till din inbjudan.';
      });
    } catch (error) {
      if (!mounted || widget.token != token) return;
      setState(() => _errorMessage = invitationFailureMessage(error));
    } finally {
      if (mounted && widget.token == token) {
        setState(() => _activating = false);
      }
    }
  }
}

String invitationFailureMessage(Object error) {
  final failure = AppFailure.from(error);
  return switch (failure.code?.toUpperCase()) {
    'INVITATION_CHECKOUT_RECONCILIATION_REQUIRED' =>
      'En påbörjad betalning behöver kontrolleras innan inbjudan kan '
          'aktiveras. Slutför inte en ny betalning. Kontakta Avelis support '
          'och försök igen när betalningen har kontrollerats. '
          'Din inbjudan finns kvar.',
    'INVITATION_INVALID_PASSWORD' =>
      'Lösenordet stämmer inte. Försök igen eller återställ lösenordet.',
    'INVITATION_PASSWORD_REQUIRED' => 'Skriv ditt lösenord för att fortsätta.',
    'INVITATION_EMAIL_CONFIRMATION_REQUIRED' =>
      'Bekräfta din e-postadress via verifieringsmejlet och öppna sedan '
          'inbjudan igen.',
    _ => failure.message,
  };
}

class _InviteEntryContent extends StatelessWidget {
  const _InviteEntryContent({
    required this.formKey,
    required this.passwordController,
    required this.state,
    required this.busy,
    required this.onContinue,
    required this.onLogout,
    required this.onPasswordReset,
    this.errorMessage,
    this.resetMessage,
  });

  final GlobalKey<FormState> formKey;
  final TextEditingController passwordController;
  final InvitationEntryResponse state;
  final bool busy;
  final VoidCallback onContinue;
  final VoidCallback onLogout;
  final VoidCallback onPasswordReset;
  final String? errorMessage;
  final String? resetMessage;

  @override
  Widget build(BuildContext context) {
    final teacherDisplayName = state.teacherDisplayName.trim();
    if (state.nextAction == InvitationEntryAction.expired) {
      return const _InviteEntryStatus(title: 'Inbjudan har gått ut');
    }
    if (state.nextAction == InvitationEntryAction.accountMismatch) {
      return _InviteEntryStatus(
        title: 'Du är inloggad på ett annat konto',
        body:
            'Inbjudan gäller ${state.email}. Logga ut från det nuvarande '
            'kontot för att fortsätta med inbjudan.',
        errorMessage: errorMessage,
        actionLabel: 'Logga ut och byt konto',
        onAction: busy ? null : onLogout,
      );
    }
    if (state.nextAction == InvitationEntryAction.unavailable) {
      return const _InviteEntryStatus(title: 'Inbjudan kan inte användas');
    }
    final createsPassword =
        state.nextAction == InvitationEntryAction.createPassword;
    final authenticates =
        state.nextAction == InvitationEntryAction.authenticate;
    final needsPassword = createsPassword || authenticates;

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Form(
          key: formKey,
          child: AutofillGroup(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(
                  teacherDisplayName.isEmpty
                      ? 'Du har blivit inbjuden'
                      : 'Du har blivit inbjuden av $teacherDisplayName',
                  style: Theme.of(context).textTheme.headlineSmall?.copyWith(
                    fontWeight: FontWeight.w700,
                  ),
                ),
                if (state.email.isNotEmpty) ...[
                  gap12,
                  Text(
                    state.email,
                    style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ],
                if (errorMessage != null) ...[
                  gap12,
                  Text(
                    errorMessage!,
                    style: TextStyle(
                      color: Theme.of(context).colorScheme.error,
                    ),
                  ),
                ],
                if (state.redeemed) ...[
                  gap12,
                  const Text(
                    'Din inbjudan är redan aktiverad. '
                    'Fortsätt till Aveli med ditt konto.',
                  ),
                ],
                if (needsPassword) ...[
                  gap24,
                  Text(
                    createsPassword
                        ? 'Skapa lösenord'
                        : 'Logga in för att fortsätta',
                    style: Theme.of(context).textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  if (authenticates) ...[
                    gap12,
                    const Text(
                      'Du har redan ett konto. Använd ditt befintliga lösenord.',
                    ),
                  ],
                  gap12,
                  TextFormField(
                    controller: passwordController,
                    enabled: !busy,
                    obscureText: true,
                    autofillHints: [
                      createsPassword
                          ? AutofillHints.newPassword
                          : AutofillHints.password,
                    ],
                    textInputAction: TextInputAction.done,
                    onFieldSubmitted: busy ? null : (_) => onContinue(),
                    decoration: InputDecoration(
                      labelText: 'Lösenord',
                      hintText: createsPassword ? 'Minst 6 tecken' : null,
                    ),
                    validator: createsPassword
                        ? _validatePassword
                        : (value) => value == null || value.isEmpty
                              ? 'Skriv ditt lösenord.'
                              : null,
                  ),
                ],
                if (authenticates && state.passwordResetAllowed) ...[
                  gap12,
                  TextButton(
                    onPressed: busy ? null : onPasswordReset,
                    child: const Text('Glömt lösenordet?'),
                  ),
                ],
                if (resetMessage != null) ...[gap12, Text(resetMessage!)],
                gap24,
                Align(
                  alignment: Alignment.center,
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(
                      maxWidth: _cardActionButtonMaxWidth,
                    ),
                    child: GradientButton(
                      onPressed: busy ? null : onContinue,
                      child: busy
                          ? const SizedBox(
                              width: 18,
                              height: 18,
                              child: CircularProgressIndicator(strokeWidth: 2),
                            )
                          : Text(
                              authenticates
                                  ? 'Logga in och fortsätt'
                                  : 'Fortsätt',
                            ),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

String? _validatePassword(String? value) {
  if (value == null || value.length < 6) {
    return 'Lösenordet måste vara minst 6 tecken.';
  }
  return null;
}

class _InviteEntryLoading extends StatelessWidget {
  const _InviteEntryLoading();

  @override
  Widget build(BuildContext context) {
    return const Card(
      child: Padding(
        padding: EdgeInsets.all(24),
        child: Center(child: CircularProgressIndicator()),
      ),
    );
  }
}

class _InviteEntryStatus extends StatelessWidget {
  const _InviteEntryStatus({
    required this.title,
    this.body,
    this.errorMessage,
    this.actionLabel,
    this.onAction,
  });

  final String title;
  final String? body;
  final String? errorMessage;
  final String? actionLabel;
  final VoidCallback? onAction;

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              title,
              style: Theme.of(
                context,
              ).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w700),
            ),
            if (body != null) ...[
              gap12,
              Text(body!, style: Theme.of(context).textTheme.bodyMedium),
            ],
            if (errorMessage != null) ...[
              gap12,
              Text(
                errorMessage!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            ],
            if (actionLabel != null) ...[
              gap24,
              GradientButton(onPressed: onAction, child: Text(actionLabel!)),
            ],
          ],
        ),
      ),
    );
  }
}
