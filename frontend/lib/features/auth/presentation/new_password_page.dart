import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/env/env_state.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/shared/utils/l10n.dart';
import 'package:aveli/shared/utils/snack.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';

const double _authActionButtonMaxWidth = 320;

class NewPasswordPage extends ConsumerStatefulWidget {
  const NewPasswordPage({super.key, required this.token});

  final String? token;

  @override
  ConsumerState<NewPasswordPage> createState() => _NewPasswordPageState();
}

class _NewPasswordPageState extends ConsumerState<NewPasswordPage> {
  final _formKey = GlobalKey<FormState>();
  final _passwordCtrl = TextEditingController();
  final _confirmCtrl = TextEditingController();
  bool _busy = false;
  String? _errorMessage;

  @override
  void dispose() {
    _passwordCtrl.dispose();
    _confirmCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final envInfo = ref.watch(envInfoProvider);
    final envBlocked = envInfo.hasIssues;
    final hasToken = (widget.token?.trim().isNotEmpty ?? false);
    final l10n = context.l10n;

    if (!hasToken) {
      return AppScaffold(
        title: l10n.authNewPasswordTitle,
        showHomeAction: false,
        body: SafeArea(
          top: false,
          child: Center(
            child: SingleChildScrollView(
              padding: const EdgeInsets.all(16),
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 420),
                child: Card(
                  child: Padding(
                    padding: const EdgeInsets.all(24),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Text(
                          l10n.authInvalidResetLinkTitle,
                          style: Theme.of(context).textTheme.headlineSmall
                              ?.copyWith(fontWeight: FontWeight.w700),
                        ),
                        const SizedBox(height: 16),
                        Text(l10n.authInvalidResetLinkBody),
                        const SizedBox(height: 24),
                        Align(
                          alignment: Alignment.center,
                          child: ConstrainedBox(
                            constraints: const BoxConstraints(
                              maxWidth: _authActionButtonMaxWidth,
                            ),
                            child: GradientButton(
                              onPressed: () =>
                                  context.goNamed(AppRoute.forgotPassword),
                              child: Text(l10n.authRequestNewLink),
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      );
    }

    return AppScaffold(
      title: l10n.authNewPasswordTitle,
      showHomeAction: false,
      body: SafeArea(
        top: false,
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(16),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 420),
              child: Card(
                child: Padding(
                  padding: const EdgeInsets.all(24),
                  child: Form(
                    key: _formKey,
                    child: AutofillGroup(
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          if (envBlocked)
                            Padding(
                              padding: const EdgeInsets.only(bottom: 16),
                              child: Text(
                                l10n.authPasswordChangeDisabledMessage(
                                  envInfo.message,
                                ),
                                style: Theme.of(context).textTheme.bodyMedium
                                    ?.copyWith(
                                      color: Theme.of(
                                        context,
                                      ).colorScheme.error,
                                      fontWeight: FontWeight.w600,
                                    ),
                              ),
                            ),
                          Text(
                            l10n.authSetNewPasswordHeading,
                            style: Theme.of(context).textTheme.headlineSmall
                                ?.copyWith(fontWeight: FontWeight.w700),
                          ),
                          AnimatedSwitcher(
                            duration: const Duration(milliseconds: 200),
                            child: _errorMessage != null
                                ? Padding(
                                    key: const ValueKey('newpass-error'),
                                    padding: const EdgeInsets.only(top: 12),
                                    child: Text(
                                      _errorMessage!,
                                      style: Theme.of(context)
                                          .textTheme
                                          .bodyMedium
                                          ?.copyWith(
                                            color: Theme.of(
                                              context,
                                            ).colorScheme.error,
                                            fontWeight: FontWeight.w600,
                                          ),
                                    ),
                                  )
                                : const SizedBox(key: ValueKey('newpass-ok')),
                          ),
                          const SizedBox(height: 16),
                          Text(l10n.authNewPasswordInstructions),
                          const SizedBox(height: 16),
                          TextFormField(
                            controller: _passwordCtrl,
                            enabled: !envBlocked,
                            obscureText: true,
                            autofillHints: const [AutofillHints.newPassword],
                            decoration: InputDecoration(
                              labelText: l10n.authNewPasswordLabel,
                              hintText: l10n.commonPasswordHint,
                            ),
                            textInputAction: TextInputAction.next,
                            validator: _validatePassword,
                          ),
                          const SizedBox(height: 16),
                          TextFormField(
                            controller: _confirmCtrl,
                            enabled: !envBlocked,
                            obscureText: true,
                            autofillHints: const [AutofillHints.newPassword],
                            decoration: InputDecoration(
                              labelText: l10n.authConfirmNewPasswordLabel,
                            ),
                            textInputAction: TextInputAction.done,
                            onFieldSubmitted: _busy || envBlocked
                                ? null
                                : (_) => _updatePassword(context),
                            validator: _validateConfirm,
                          ),
                          const SizedBox(height: 24),
                          if (_errorMessage != null) ...[
                            const Text(
                              'Om du kom hit via en inbjudan, öppna din '
                              'ursprungliga inbjudan och begär en ny '
                              'återställningslänk där.',
                            ),
                            const SizedBox(height: 16),
                          ],
                          Align(
                            alignment: Alignment.center,
                            child: ConstrainedBox(
                              constraints: const BoxConstraints(
                                maxWidth: _authActionButtonMaxWidth,
                              ),
                              child: GradientButton(
                                onPressed: _busy || envBlocked
                                    ? null
                                    : () => _updatePassword(context),
                                child: _busy
                                    ? const SizedBox(
                                        width: 18,
                                        height: 18,
                                        child: CircularProgressIndicator(
                                          strokeWidth: 2,
                                        ),
                                      )
                                    : Text(l10n.authSaveNewPassword),
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Future<void> _updatePassword(BuildContext context) async {
    final envInfo = ref.read(envInfoProvider);
    if (envInfo.hasIssues) {
      showSnack(
        context,
        context.l10n.authPasswordChangeDisabledMessage(envInfo.message),
      );
      return;
    }

    final form = _formKey.currentState;
    if (form == null || !form.validate()) return;

    final token = widget.token!.trim();
    final password = _passwordCtrl.text;

    setState(() {
      _busy = true;
      _errorMessage = null;
    });
    try {
      final repo = ref.read(authRepositoryProvider);
      final invitationEntryPath = await repo.resetPasswordWithContinuation(
        token: token,
        newPassword: password,
      );
      if (!mounted || !context.mounted) return;
      showSnack(context, context.l10n.authPasswordUpdatedMessage);
      if (invitationEntryPath != null) {
        context.go(invitationEntryPath);
      } else {
        context.goNamed(AppRoute.login);
      }
    } catch (error, stackTrace) {
      if (!mounted || !context.mounted) return;
      final failure = AppFailure.from(error, stackTrace);
      setState(() {
        _errorMessage = failure.message;
      });
      showSnack(context, failure.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  String? _validatePassword(String? value) {
    if (value == null || value.length < 6) {
      return context.l10n.authPasswordMinLength;
    }
    return null;
  }

  String? _validateConfirm(String? value) {
    if (value == null || value.isEmpty) {
      return context.l10n.authConfirmPasswordRequired;
    }
    if (value != _passwordCtrl.text) {
      return context.l10n.authPasswordsDoNotMatch;
    }
    return null;
  }
}
