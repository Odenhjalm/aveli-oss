import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/consent/consent_service.dart';
import 'package:aveli/core/routing/auth_redirect.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/env/env_state.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/gift_cards/application/pending_signup_gift.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/utils/l10n.dart';
import 'package:aveli/shared/utils/snack.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';

const double _authActionButtonMaxWidth = 320;

class SignupPage extends ConsumerStatefulWidget {
  const SignupPage({
    super.key,
    this.initialEmail,
    this.redirectPath,
    this.invitationCode,
  });

  final String? initialEmail;
  final String? redirectPath;
  final String? invitationCode;

  @override
  ConsumerState<SignupPage> createState() => _SignupPageState();
}

class _SignupPageState extends ConsumerState<SignupPage> {
  final GlobalKey<FormState> _formKey = GlobalKey<FormState>();
  final TextEditingController _emailCtrl = TextEditingController();
  final TextEditingController _passwordCtrl = TextEditingController();
  final TextEditingController _giftCodeCtrl = TextEditingController();
  ProviderSubscription<AuthState>? _giftRegistrationListener;
  bool _hasGiftCard = false;
  bool _giftSignupCompleted = false;
  String? _giftCodeForHandoff;
  String? _registeredGiftAccountId;

  @override
  void initState() {
    super.initState();
    final email = widget.initialEmail?.trim();
    if (email != null && email.isNotEmpty) {
      _emailCtrl.text = email;
    }
  }

  @override
  void dispose() {
    _emailCtrl.dispose();
    _passwordCtrl.dispose();
    _giftCodeCtrl.dispose();
    _giftCodeForHandoff = null;
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final envInfo = ref.watch(envInfoProvider);
    final authState = ref.watch(authControllerProvider);
    final envBlocked = envInfo.hasIssues;
    final busy = authState.isLoading;
    final textTheme = Theme.of(context).textTheme;
    final l10n = context.l10n;
    final giftsAvailable = !ref.watch(appConfigProvider).isIosOrientedRuntime;
    return AppScaffold(
      title: l10n.commonCreateAccount,
      showHomeAction: false,
      body: SafeArea(
        top: false,
        child: Center(
          child: SingleChildScrollView(
            padding: p16,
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
                                l10n.authSignupDisabledMessage(envInfo.message),
                                style: textTheme.bodyMedium?.copyWith(
                                  color: Theme.of(context).colorScheme.error,
                                  fontWeight: FontWeight.w600,
                                ),
                              ),
                            ),
                          Text(
                            l10n.commonCreateAccount,
                            style: textTheme.headlineSmall?.copyWith(
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                          AnimatedSwitcher(
                            duration: const Duration(milliseconds: 200),
                            child: authState.error != null
                                ? Padding(
                                    key: const ValueKey('signup-error'),
                                    padding: const EdgeInsets.only(top: 12),
                                    child: Text(
                                      authState.error!,
                                      style: textTheme.bodyMedium?.copyWith(
                                        color: Theme.of(
                                          context,
                                        ).colorScheme.error,
                                        fontWeight: FontWeight.w600,
                                      ),
                                    ),
                                  )
                                : const SizedBox(key: ValueKey('signup-ok')),
                          ),
                          gap24,
                          TextFormField(
                            controller: _emailCtrl,
                            enabled: !envBlocked,
                            keyboardType: TextInputType.emailAddress,
                            autofillHints: const [AutofillHints.email],
                            textInputAction: TextInputAction.next,
                            decoration: InputDecoration(
                              labelText: l10n.commonEmailAddress,
                              hintText: l10n.commonEmailHint,
                            ),
                            validator: _validateEmail,
                          ),
                          gap16,
                          TextFormField(
                            controller: _passwordCtrl,
                            enabled: !envBlocked,
                            obscureText: true,
                            autofillHints: const [AutofillHints.newPassword],
                            textInputAction: TextInputAction.done,
                            onFieldSubmitted: busy || envBlocked
                                ? null
                                : (_) => _signUp(context),
                            decoration: InputDecoration(
                              labelText: l10n.commonPassword,
                              hintText: l10n.commonPasswordHint,
                            ),
                            validator: _validatePassword,
                          ),
                          if (giftsAvailable) ...[
                            gap16,
                            CheckboxListTile(
                              key: const ValueKey('signup-gift-checkbox'),
                              value: _hasGiftCard,
                              onChanged: busy || envBlocked
                                  ? null
                                  : (checked) {
                                      setState(() {
                                        _hasGiftCard = checked ?? false;
                                        if (!_hasGiftCard) {
                                          _giftCodeCtrl.clear();
                                        }
                                      });
                                      if (!_hasGiftCard) {
                                        ref
                                            .read(
                                              pendingSignupGiftProvider
                                                  .notifier,
                                            )
                                            .clear();
                                      }
                                    },
                              contentPadding: EdgeInsets.zero,
                              controlAffinity: ListTileControlAffinity.leading,
                              title: const Text('Lämna in presentkort'),
                            ),
                            if (_hasGiftCard) ...[
                              const SizedBox(height: 8),
                              TextFormField(
                                key: const ValueKey('signup-gift-code'),
                                controller: _giftCodeCtrl,
                                enabled: !busy && !envBlocked,
                                autocorrect: false,
                                enableSuggestions: false,
                                maxLength: 100,
                                textInputAction: TextInputAction.done,
                                decoration: const InputDecoration(
                                  labelText: 'Presentkortskod',
                                  hintText: 'Klistra in koden du har fått',
                                  counterText: '',
                                ),
                                validator: (value) =>
                                    value == null || value.trim().isEmpty
                                    ? 'Ange koden från ditt presentkort.'
                                    : null,
                                onFieldSubmitted: busy || envBlocked
                                    ? null
                                    : (_) => _signUp(context),
                              ),
                            ],
                          ],
                          gap24,
                          Align(
                            alignment: Alignment.center,
                            child: ConstrainedBox(
                              constraints: const BoxConstraints(
                                maxWidth: _authActionButtonMaxWidth,
                              ),
                              child: GradientButton(
                                onPressed: busy || envBlocked
                                    ? null
                                    : () => _signUp(context),
                                child: busy
                                    ? const SizedBox(
                                        width: 18,
                                        height: 18,
                                        child: CircularProgressIndicator(
                                          strokeWidth: 2,
                                        ),
                                      )
                                    : Text(l10n.commonCreateAccount),
                              ),
                            ),
                          ),
                          gap12,
                          TextButton(
                            onPressed: busy || envBlocked
                                ? null
                                : () => context.goNamed(
                                    AppRoute.login,
                                    queryParameters: authRedirectParameters(
                                      widget.redirectPath,
                                    ),
                                  ),
                            child: Text(l10n.authSignupPrompt),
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

  Future<void> _signUp(BuildContext context) async {
    final envInfo = ref.read(envInfoProvider);
    if (envInfo.hasIssues) {
      showSnack(
        context,
        context.l10n.authSignupDisabledMessage(envInfo.message),
      );
      return;
    }

    final form = _formKey.currentState;
    if (form == null || !form.validate()) return;

    final email = _emailCtrl.text.trim();
    final password = _passwordCtrl.text;
    final giftCode =
        _hasGiftCard && !ref.read(appConfigProvider).isIosOrientedRuntime
        ? _giftCodeCtrl.text.trim()
        : null;
    final destination = giftCode != null
        ? RoutePath.giftCardRedeem
        : widget.redirectPath;
    final signupLocation = GoRouterState.of(context).uri.toString();

    try {
      final controller = ref.read(authControllerProvider.notifier);
      final container = ProviderScope.containerOf(context, listen: false);
      if (giftCode != null) {
        container.read(pendingSignupGiftProvider.notifier).clear();
        _watchGiftRegistration(container, giftCode);
        context.replace(
          Uri(
            path: RoutePath.signup,
            queryParameters: authRedirectParameters(destination),
          ).toString(),
        );
      }
      await controller.register(
        email,
        password,
        invitationCode: _resolvedInvitationCode(),
      );
      if (giftCode != null && !_giftSignupCompleted) return;
      _trackCompletedRegistration(
        container,
        accountId: giftCode != null ? _registeredGiftAccountId : null,
      );
      if (!mounted || !context.mounted) return;
      showSnack(context, context.l10n.authSignupSuccessMessage);
      final redirect = destination;
      if (redirect != null && redirect.startsWith('/')) {
        context.go(redirect);
      } else {
        context.goNamed(AppRoute.home);
      }
    } catch (error) {
      if (!mounted || !context.mounted) return;
      if (giftCode != null) context.replace(signupLocation);
      final message = error is AppFailure
          ? error.message
          : ref.read(authControllerProvider).error ??
                context.l10n.authGenericFailure;
      showSnack(context, message);
    } finally {
      _giftRegistrationListener?.close();
      _giftRegistrationListener = null;
      _giftCodeForHandoff = null;
    }
  }

  void _watchGiftRegistration(ProviderContainer container, String code) {
    _giftRegistrationListener?.close();
    _giftSignupCompleted = false;
    _giftCodeForHandoff = code;
    _registeredGiftAccountId = null;
    var started = false;
    var finished = false;
    _giftRegistrationListener = container.listen<AuthState>(
      authControllerProvider,
      (previous, next) {
        if (finished) return;
        if (!started) {
          started = next.isLoading && !next.hasStoredToken;
          if (!started) finished = true;
          return;
        }
        finished = true;
        final userId = next.sessionUserId;
        if (next.isLoading ||
            !next.hasStoredToken ||
            next.error != null ||
            userId == null ||
            userId.isEmpty) {
          return;
        }
        _giftSignupCompleted = true;
        _registeredGiftAccountId = userId;
        final handoffCode = _giftCodeForHandoff;
        if (mounted && handoffCode != null) {
          container
              .read(pendingSignupGiftProvider.notifier)
              .store(
                code: handoffCode,
                registeredUserId: userId,
                sessionGeneration: next.sessionGeneration,
              );
        }
      },
    );
  }

  void _trackCompletedRegistration(
    ProviderContainer container, {
    String? accountId,
  }) {
    accountId ??= container.read(authControllerProvider).sessionUserId;
    if (accountId == null || accountId.isEmpty) return;
    unawaited(
      container
          .read(consentServiceProvider.notifier)
          .trackCompleteRegistration(accountId: accountId),
    );
  }

  String? _validateEmail(String? value) {
    final email = value?.trim() ?? '';
    if (email.isEmpty) {
      return context.l10n.authEmailRequired;
    }
    final regex = RegExp(r'^[^\s@]+@[^\s@]+\.[^\s@]+$');
    if (!regex.hasMatch(email)) {
      return context.l10n.authEmailInvalid;
    }
    return null;
  }

  String? _resolvedInvitationCode() {
    final direct = widget.invitationCode?.trim();
    return direct != null && direct.isNotEmpty ? direct : null;
  }

  String? _validatePassword(String? value) {
    final password = value ?? '';
    if (password.length < 6) {
      return context.l10n.authPasswordMinLength;
    }
    return null;
  }
}
