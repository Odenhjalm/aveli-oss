import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/utils/l10n.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';

const double _authActionButtonMaxWidth = 320;

enum _VerifyPageState { checking, needsAction, verified, failed }

class VerifyEmailPage extends ConsumerStatefulWidget {
  const VerifyEmailPage({super.key, required this.token});

  final String? token;

  @override
  ConsumerState<VerifyEmailPage> createState() => _VerifyEmailPageState();
}

class _VerifyEmailPageState extends ConsumerState<VerifyEmailPage> {
  _VerifyPageState _pageState = _VerifyPageState.checking;
  bool _isResending = false;
  String? _resendMessage;
  String? _resendError;

  @override
  void initState() {
    super.initState();
    unawaited(_verifyEmail());
  }

  @override
  Widget build(BuildContext context) {
    final profile = ref.watch(authControllerProvider).profile;
    final email = _resendTargetEmail;
    final l10n = context.l10n;

    return AppScaffold(
      title: l10n.authVerifyEmailTitle,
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
                  child: switch (_pageState) {
                    _VerifyPageState.checking => const _VerifyEmailLoading(),
                    _VerifyPageState.verified => _VerifyEmailSuccess(
                      showLoginButton: profile == null,
                    ),
                    _VerifyPageState.needsAction => _VerifyEmailPanel(
                      title: l10n.authVerifyEmailCheckTitle,
                      description: email != null
                          ? l10n.authVerifyEmailSentTo(email)
                          : l10n.authVerifyEmailGenericInstruction,
                      resendMessage: _resendMessage,
                      resendError: _resendError,
                      isResending: _isResending,
                      onResend: email == null ? null : _resendVerificationEmail,
                      actionLabel: l10n.authGoToLogin,
                      onAction: () => context.goNamed(AppRoute.login),
                    ),
                    _VerifyPageState.failed => _VerifyEmailPanel(
                      title: l10n.authVerifyEmailFailedTitle,
                      description: l10n.authVerifyEmailFailedBody,
                      resendMessage: _resendMessage,
                      resendError: _resendError,
                      isResending: _isResending,
                      onResend: email == null ? null : _resendVerificationEmail,
                      actionLabel: l10n.authGoToLogin,
                      onAction: () => context.goNamed(AppRoute.login),
                    ),
                  },
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  String? get _resendTargetEmail {
    final profileEmail = ref.read(authControllerProvider).profile?.email.trim();
    if (profileEmail == null || profileEmail.isEmpty) {
      return null;
    }
    return profileEmail;
  }

  Future<void> _verifyEmail() async {
    final token = widget.token?.trim();
    if (token == null || token.isEmpty) {
      if (!mounted) return;
      setState(() => _pageState = _VerifyPageState.needsAction);
      return;
    }

    try {
      await ref.read(authRepositoryProvider).verifyEmail(token);
      await ref.read(authControllerProvider.notifier).loadSession();
      if (!mounted) return;
      setState(() => _pageState = _VerifyPageState.verified);
    } on DioException catch (error) {
      if (!mounted) return;
      final failure = AppFailure.from(error);
      setState(() {
        _pageState = _VerifyPageState.failed;
        _resendError = failure.message;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _pageState = _VerifyPageState.failed;
        _resendError = context.l10n.authVerifyEmailUnableGeneric;
      });
    }
  }

  Future<void> _resendVerificationEmail() async {
    final email = _resendTargetEmail;
    if (email == null) {
      if (!mounted) return;
      setState(() {
        _resendError = context.l10n.authVerifyEmailMissingTarget;
        _resendMessage = null;
      });
      return;
    }

    setState(() {
      _isResending = true;
      _resendError = null;
      _resendMessage = null;
    });

    try {
      await ref.read(authRepositoryProvider).sendVerificationEmail(email);
      if (!mounted) return;
      setState(() {
        _resendMessage = context.l10n.authVerifyEmailSentAgain;
      });
    } on DioException catch (error) {
      if (!mounted) return;
      final failure = AppFailure.from(error);
      setState(() {
        _resendError = failure.message;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _resendError = context.l10n.authVerifyEmailSendFailed;
      });
    } finally {
      if (mounted) {
        setState(() => _isResending = false);
      }
    }
  }
}

class _VerifyEmailLoading extends StatelessWidget {
  const _VerifyEmailLoading();

  @override
  Widget build(BuildContext context) {
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const Center(child: CircularProgressIndicator()),
        const SizedBox(height: 24),
        Text(context.l10n.authVerifyEmailLoading, textAlign: TextAlign.center),
      ],
    );
  }
}

class _VerifyEmailSuccess extends StatelessWidget {
  const _VerifyEmailSuccess({required this.showLoginButton});

  final bool showLoginButton;

  @override
  Widget build(BuildContext context) {
    final textTheme = Theme.of(context).textTheme;
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(
          context.l10n.authVerifyEmailSuccessTitle,
          textAlign: TextAlign.center,
          style: textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w700),
        ),
        gap16,
        Text(
          showLoginButton
              ? context.l10n.authVerifyEmailSuccessLoginBody
              : context.l10n.authVerifyEmailSuccessAutoBody,
          textAlign: TextAlign.center,
          style: textTheme.bodyMedium,
        ),
        if (showLoginButton) ...[
          gap24,
          Align(
            alignment: Alignment.center,
            child: ConstrainedBox(
              constraints: const BoxConstraints(
                maxWidth: _authActionButtonMaxWidth,
              ),
              child: GradientButton(
                onPressed: () => context.goNamed(AppRoute.login),
                child: Text(context.l10n.authGoToLogin),
              ),
            ),
          ),
        ],
      ],
    );
  }
}

class _VerifyEmailPanel extends StatelessWidget {
  const _VerifyEmailPanel({
    required this.title,
    required this.description,
    required this.resendMessage,
    required this.resendError,
    required this.isResending,
    required this.onResend,
    required this.actionLabel,
    required this.onAction,
  });

  final String title;
  final String description;
  final String? resendMessage;
  final String? resendError;
  final bool isResending;
  final Future<void> Function()? onResend;
  final String actionLabel;
  final VoidCallback onAction;

  @override
  Widget build(BuildContext context) {
    final textTheme = Theme.of(context).textTheme;
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(
          title,
          textAlign: TextAlign.center,
          style: textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w700),
        ),
        gap16,
        Text(
          description,
          textAlign: TextAlign.center,
          style: textTheme.bodyMedium,
        ),
        if (resendMessage != null) ...[
          gap16,
          Text(
            resendMessage!,
            textAlign: TextAlign.center,
            style: textTheme.bodyMedium?.copyWith(
              color: Theme.of(context).colorScheme.primary,
              fontWeight: FontWeight.w600,
            ),
          ),
        ],
        if (resendError != null) ...[
          gap16,
          Text(
            resendError!,
            textAlign: TextAlign.center,
            style: textTheme.bodyMedium?.copyWith(
              color: Theme.of(context).colorScheme.error,
              fontWeight: FontWeight.w600,
            ),
          ),
        ],
        if (onResend != null) ...[
          gap24,
          Align(
            alignment: Alignment.center,
            child: ConstrainedBox(
              constraints: const BoxConstraints(
                maxWidth: _authActionButtonMaxWidth,
              ),
              child: GradientButton(
                onPressed: isResending ? null : () => unawaited(onResend!()),
                child: isResending
                    ? const SizedBox(
                        width: 18,
                        height: 18,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : Text(context.l10n.authResendVerification),
              ),
            ),
          ),
        ],
        gap12,
        TextButton(
          onPressed: isResending ? null : onAction,
          child: Text(actionLabel),
        ),
      ],
    );
  }
}
