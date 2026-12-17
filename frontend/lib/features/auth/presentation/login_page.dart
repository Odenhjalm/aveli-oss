import 'package:aveli/features/invitations/presentation/android_invitation_app_button.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/env/env_state.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/routing/auth_redirect.dart';
import 'package:aveli/core/routing/hash_url_hygiene.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/utils/l10n.dart';
import 'package:aveli/shared/utils/snack.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';
import 'package:aveli/shared/widgets/gradient_text.dart';

const double _authActionButtonMaxWidth = 320;

bool _isMembershipCheckoutRedirect(String redirect) {
  final path = Uri.tryParse(redirect)?.path ?? redirect;
  return path == RoutePath.checkoutMembership || path == RoutePath.subscribe;
}

class LoginPage extends ConsumerStatefulWidget {
  const LoginPage({super.key, this.redirectPath, this.invitationCode});

  final String? redirectPath;
  final String? invitationCode;

  @override
  ConsumerState<LoginPage> createState() => _LoginPageState();
}

class _LoginPageState extends ConsumerState<LoginPage> {
  final _formKey = GlobalKey<FormState>();
  final _emailCtrl = TextEditingController();
  final _passwordCtrl = TextEditingController();

  @override
  void dispose() {
    _emailCtrl.dispose();
    _passwordCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final envInfo = ref.watch(envInfoProvider);
    final auth = ref.watch(authControllerProvider);
    final envBlocked = envInfo.hasIssues;
    final textTheme = Theme.of(context).textTheme;
    final l10n = context.l10n;

    return AppScaffold(
      title: l10n.commonLogin,
      showHomeAction: false,
      logoSize: 0,
      contentPadding: EdgeInsets.zero,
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
                          if (widget.redirectPath != null)
                            AndroidInvitationAppButton(location: widget.redirectPath),
                          if (envBlocked)
                            Padding(
                              padding: const EdgeInsets.only(bottom: 16),
                              child: Text(
                                l10n.authLoginDisabledMessage(envInfo.message),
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
                            l10n.commonLogin,
                            style: textTheme.headlineSmall?.copyWith(
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                          Align(
                            alignment: Alignment.centerLeft,
                            child: TextButton.icon(
                              onPressed: _backFromLogin,
                              icon: const Icon(Icons.arrow_back),
                              label: Text(l10n.commonBack),
                            ),
                          ),
                          AnimatedSwitcher(
                            duration: const Duration(milliseconds: 200),
                            child: auth.error != null
                                ? Padding(
                                    key: const ValueKey('login-error'),
                                    padding: const EdgeInsets.only(top: 12),
                                    child: Text(
                                      auth.error!,
                                      style: textTheme.bodyMedium?.copyWith(
                                        color: Theme.of(
                                          context,
                                        ).colorScheme.error,
                                        fontWeight: FontWeight.w600,
                                      ),
                                    ),
                                  )
                                : const SizedBox(key: ValueKey('login-ok')),
                          ),
                          gap24,
                          TextFormField(
                            controller: _emailCtrl,
                            enabled: !envBlocked,
                            keyboardType: TextInputType.emailAddress,
                            autofillHints: const [AutofillHints.username],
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
                            autofillHints: const [AutofillHints.password],
                            textInputAction: TextInputAction.done,
                            onFieldSubmitted: auth.isLoading || envBlocked
                                ? null
                                : (_) => _submit(context),
                            decoration: InputDecoration(
                              labelText: l10n.commonPassword,
                              hintText: l10n.commonPasswordHint,
                            ),
                            validator: _validatePassword,
                          ),
                          gap24,
                          Align(
                            alignment: Alignment.center,
                            child: ConstrainedBox(
                              constraints: const BoxConstraints(
                                maxWidth: _authActionButtonMaxWidth,
                              ),
                              child: GradientButton(
                                onPressed: auth.isLoading || envBlocked
                                    ? null
                                    : () => _submit(context),
                                child: auth.isLoading
                                    ? const SizedBox(
                                        width: 18,
                                        height: 18,
                                        child: CircularProgressIndicator(
                                          strokeWidth: 2,
                                        ),
                                      )
                                    : Text(l10n.commonLogin),
                              ),
                            ),
                          ),
                          gap12,
                          TextButton(
                            onPressed: auth.isLoading || envBlocked
                                ? null
                                : () => context.goNamed(
                                    AppRoute.signup,
                                    queryParameters: authRedirectParameters(
                                      widget.redirectPath,
                                    ),
                                  ),
                            child: GradientText(
                              l10n.commonCreateAccount,
                              style: textTheme.bodyMedium ?? const TextStyle(),
                            ),
                          ),
                          TextButton(
                            onPressed: auth.isLoading || envBlocked
                                ? null
                                : () =>
                                      context.goNamed(AppRoute.forgotPassword),
                            child: GradientText(
                              l10n.authForgotPasswordAction,
                              style: textTheme.bodyMedium ?? const TextStyle(),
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

  void _backFromLogin() {
    final target = widget.redirectPath;
    final course = publicCourseOverview(
      target == null ? null : Uri.tryParse(target),
    );
    if (course == null) {
      context.goNamed(AppRoute.landing);
    } else if (context.canPop()) {
      context.pop();
    } else if (kIsWeb && GoRouterState.of(context).extra == webHistoryEntry) {
      backInBrowserHistory();
    } else {
      context.go(course);
    }
  }

  Future<void> _submit(BuildContext context) async {
    final envInfo = ref.read(envInfoProvider);
    if (envInfo.hasIssues) {
      showSnack(
        context,
        context.l10n.authLoginDisabledMessage(envInfo.message),
      );
      return;
    }

    final form = _formKey.currentState;
    if (form == null || !form.validate()) return;

    final email = _emailCtrl.text.trim();
    final password = _passwordCtrl.text;

    final controller = ref.read(authControllerProvider.notifier);
    try {
      await controller.login(
        email,
        password,
        invitationCode: _resolvedInvitationCode(),
      );
      if (!mounted || !context.mounted) return;
      showSnack(context, context.l10n.authLoginSuccess(email));
      final redirect = widget.redirectPath;
      if (redirect != null &&
          redirect.startsWith('/') &&
          !_isMembershipCheckoutRedirect(redirect)) {
        context.go(redirect);
      } else {
        context.goNamed(AppRoute.home);
      }
    } catch (error) {
      if (!mounted || !context.mounted) return;
      final message = error is AppFailure
          ? error.message
          : ref.read(authControllerProvider).error ??
                context.l10n.authLoginFailureGeneric;
      showSnack(context, message);
    }
  }

  String? _resolvedInvitationCode() {
    final direct = widget.invitationCode?.trim();
    return direct != null && direct.isNotEmpty ? direct : null;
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

  String? _validatePassword(String? value) {
    if (value == null || value.length < 6) {
      return context.l10n.authPasswordMinLength;
    }
    return null;
  }
}
