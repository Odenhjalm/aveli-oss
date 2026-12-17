import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/features/account_deletion/application/account_deletion_controller.dart';
import 'package:aveli/features/account_deletion/data/account_deletion_repository.dart';

const _confirmationPhrase = 'RADERA MITT KONTO';

class AccountDeletionEntry extends ConsumerWidget {
  const AccountDeletionEntry({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final enabled = ref.watch(appConfigProvider).accountDeletionFrontendEnabled;
    if (!enabled) return const SizedBox.shrink();

    final color = Theme.of(context).colorScheme.error;
    return OutlinedButton.icon(
      onPressed: () => showAccountDeletionDialog(context),
      style: OutlinedButton.styleFrom(foregroundColor: color),
      icon: const Icon(Icons.delete_forever_rounded),
      label: const Text('Ta bort konto'),
    );
  }
}

Future<void> showAccountDeletionDialog(BuildContext context) {
  return showDialog<void>(
    context: context,
    barrierDismissible: false,
    builder: (_) => const AccountDeletionDialog(),
  );
}

class AccountDeletionDialog extends ConsumerStatefulWidget {
  const AccountDeletionDialog({super.key});

  @override
  ConsumerState<AccountDeletionDialog> createState() =>
      _AccountDeletionDialogState();
}

class _AccountDeletionDialogState extends ConsumerState<AccountDeletionDialog> {
  final TextEditingController _confirmationController = TextEditingController();
  final TextEditingController _passwordController = TextEditingController();
  bool _confirmedIrreversible = false;
  bool _acknowledgedPremiumAccessRelinquish = false;

  @override
  void initState() {
    super.initState();
    Future<void>.microtask(
      () =>
          ref.read(accountDeletionControllerProvider.notifier).loadPreflight(),
    );
  }

  @override
  void dispose() {
    _confirmationController.dispose();
    _passwordController.dispose();
    super.dispose();
  }

  bool _canSubmit(AccountDeletionPreflight? preflight) {
    final requiresRelinquish =
        preflight?.requiresPremiumAccessRelinquishAcknowledgement ?? false;
    return _confirmedIrreversible &&
        (!(preflight?.requiresReauthentication ?? false) ||
            _passwordController.text.isNotEmpty) &&
        (!requiresRelinquish || _acknowledgedPremiumAccessRelinquish) &&
        _confirmationController.text.trim() == _confirmationPhrase;
  }

  Future<void> _execute() async {
    final preflight = ref.read(accountDeletionControllerProvider).preflight;
    if (!_canSubmit(preflight)) return;
    final router = GoRouter.of(context);
    final navigator = Navigator.of(context, rootNavigator: true);
    final messenger = ScaffoldMessenger.of(context);
    final password = preflight?.requiresReauthentication == true
        ? _passwordController.text
        : null;
    _passwordController.clear();
    final result = await ref
        .read(accountDeletionControllerProvider.notifier)
        .executeConfirmed(
          premiumAccessRelinquishAcknowledged:
              _acknowledgedPremiumAccessRelinquish,
          password: password,
        );
    if (!mounted || result == null) return;

    if (result.clearAuth && (result.isCompleted || result.needsSupport)) {
      final message = result.needsSupport
          ? 'Kontot är stängt och du kan inte längre logga in, men en sista kontroll behöver slutföras av support. Bokföringsunderlag sparas enligt lag.'
          : result.replay
          ? 'Kontot var redan avslutat. Du är utloggad.'
          : 'Kontot är avslutat. Du är utloggad.';
      await ref
          .read(authControllerProvider.notifier)
          .clearAfterAccountDeletion();
      if (!mounted) return;
      navigator.pop();
      router.goNamed(AppRoute.landing);
      messenger.showSnackBar(SnackBar(content: Text(message)));
    }
  }

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(accountDeletionControllerProvider);
    final titleStyle = Theme.of(
      context,
    ).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w800);
    final media = MediaQuery.of(context);
    final maxContentHeight =
        (media.size.height - media.viewInsets.vertical - 220)
            .clamp(220.0, 560.0)
            .toDouble();

    return AlertDialog(
      insetPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 24),
      title: Text('Ta bort konto', style: titleStyle),
      content: ConstrainedBox(
        constraints: BoxConstraints(maxWidth: 520, maxHeight: maxContentHeight),
        child: SingleChildScrollView(child: _buildContent(context, state)),
      ),
      actions: [
        TextButton(
          onPressed: state.isBusy
              ? null
              : () => Navigator.of(context, rootNavigator: true).pop(),
          child: const Text('Avbryt'),
        ),
        if (state.phase == AccountDeletionViewPhase.eligible)
          FilledButton.icon(
            onPressed: _canSubmit(state.preflight) && !state.isBusy
                ? _execute
                : null,
            icon: const Icon(Icons.delete_forever_rounded),
            label: const Text('Bekräfta radering'),
          ),
      ],
    );
  }

  Widget _buildContent(BuildContext context, AccountDeletionViewState state) {
    switch (state.phase) {
      case AccountDeletionViewPhase.idle:
      case AccountDeletionViewPhase.loadingPreflight:
        return const _DialogStatus(
          icon: Icons.hourglass_empty_rounded,
          title: 'Kontrollerar konto',
          body: 'Vi kontrollerar om kontot kan raderas innan du fortsätter.',
          loading: true,
        );
      case AccountDeletionViewPhase.unavailable:
        return const _DialogStatus(
          icon: Icons.lock_outline_rounded,
          title: 'Radering är inte tillgänglig än',
          body:
              'Kontoradering är inte öppen i appen just nu. Försök igen senare.',
        );
      case AccountDeletionViewPhase.blocked:
        return _BlockedContent(preflight: state.preflight);
      case AccountDeletionViewPhase.eligible:
        return _ConfirmationContent(
          preflight: state.preflight,
          controller: _confirmationController,
          passwordController: _passwordController,
          errorMessage: state.message,
          confirmedIrreversible: _confirmedIrreversible,
          acknowledgedPremiumAccessRelinquish:
              _acknowledgedPremiumAccessRelinquish,
          onConfirmedChanged: (value) {
            setState(() => _confirmedIrreversible = value ?? false);
          },
          onPremiumAccessRelinquishChanged: (value) {
            setState(
              () => _acknowledgedPremiumAccessRelinquish = value ?? false,
            );
          },
          onTextChanged: (_) => setState(() {}),
        );
      case AccountDeletionViewPhase.executing:
        return const _DialogStatus(
          icon: Icons.sync_rounded,
          title: 'Väntar på bekräftelse',
          body: 'Raderingen körs och bekräftas av systemet innan du loggas ut.',
          loading: true,
        );
      case AccountDeletionViewPhase.completed:
        return const _DialogStatus(
          icon: Icons.check_circle_outline_rounded,
          title: 'Kontot är avslutat',
          body: 'Vi skickar dig till startsidan och rensar lokal inloggning.',
        );
      case AccountDeletionViewPhase.recoveryRequired:
        return const _DialogStatus(
          icon: Icons.support_agent_rounded,
          title: 'Support behöver slutföra detta',
          body:
              'Kontot är stängt och du kan inte längre logga in, men en sista kontroll kunde inte bekräftas automatiskt. Support slutför den; du behöver inte göra något mer. Bokföringsunderlag sparas enligt lag, allt annat personligt tas bort.',
        );
      case AccountDeletionViewPhase.sessionExpired:
        return _DialogStatus(
          icon: Icons.lock_clock_rounded,
          title: 'Sessionen har gått ut',
          body:
              state.message ??
              'Logga in igen för att fortsätta. Detta betyder inte att kontot har raderats.',
        );
      case AccountDeletionViewPhase.error:
        return _DialogStatus(
          icon: Icons.error_outline_rounded,
          title: 'Raderingen kunde inte förberedas',
          body: state.message ?? 'Försök igen senare.',
        );
    }
  }
}

class _ConfirmationContent extends StatelessWidget {
  const _ConfirmationContent({
    required this.preflight,
    required this.controller,
    required this.passwordController,
    this.errorMessage,
    required this.confirmedIrreversible,
    required this.acknowledgedPremiumAccessRelinquish,
    required this.onConfirmedChanged,
    required this.onPremiumAccessRelinquishChanged,
    required this.onTextChanged,
  });

  final AccountDeletionPreflight? preflight;
  final TextEditingController controller;
  final TextEditingController passwordController;
  final String? errorMessage;
  final bool confirmedIrreversible;
  final bool acknowledgedPremiumAccessRelinquish;
  final ValueChanged<bool?> onConfirmedChanged;
  final ValueChanged<bool?> onPremiumAccessRelinquishChanged;
  final ValueChanged<String> onTextChanged;

  @override
  Widget build(BuildContext context) {
    final errorColor = Theme.of(context).colorScheme.error;
    final requiresRelinquish =
        preflight?.requiresPremiumAccessRelinquishAcknowledgement ?? false;
    final notices = [
      ...?preflight?.temporaryBlockers,
      ...?preflight?.archivalNotices,
      ...?preflight?.informationalNotices,
    ];
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(Icons.warning_amber_rounded, color: errorColor, size: 36),
        const SizedBox(height: 12),
        const Text(
          'Det här avslutar ditt konto och gör sessioner på andra enheter ogiltiga.',
        ),
        const SizedBox(height: 8),
        const Text(
          'Aveli visar bara raderingen som klar när kontrollen är färdig. Stäng inte appen medan detta pågår.',
        ),
        if (notices.isNotEmpty) ...[
          const SizedBox(height: 16),
          _NoticeList(items: notices),
        ],
        const SizedBox(height: 16),
        CheckboxListTile(
          contentPadding: EdgeInsets.zero,
          value: confirmedIrreversible,
          onChanged: onConfirmedChanged,
          title: const Text(
            'Jag förstår att raderingen är bindande och inte kan ångras.',
          ),
          controlAffinity: ListTileControlAffinity.leading,
        ),
        if (requiresRelinquish)
          CheckboxListTile(
            contentPadding: EdgeInsets.zero,
            value: acknowledgedPremiumAccessRelinquish,
            onChanged: onPremiumAccessRelinquishChanged,
            title: const Text(
              'Jag förstår att resterande premiumåtkomst avslutas direkt, att raderingen är bindande och att köpt, beviljad, kupongbaserad eller manuell åtkomst som är kopplad till kontot kanske inte kan återställas.',
            ),
            controlAffinity: ListTileControlAffinity.leading,
          ),
        const SizedBox(height: 12),
        TextField(
          controller: controller,
          onChanged: onTextChanged,
          decoration: const InputDecoration(
            labelText: 'Skriv RADERA MITT KONTO',
            helperText: 'Detta är bara en säkerhetsbekräftelse i appen.',
          ),
        ),
        if (preflight?.requiresReauthentication ?? false) ...[
          const SizedBox(height: 12),
          TextField(
            controller: passwordController,
            obscureText: true,
            enableSuggestions: false,
            autocorrect: false,
            onChanged: onTextChanged,
            decoration: const InputDecoration(
              labelText: 'Ditt lösenord',
              helperText: 'Bekräfta att det är du som avslutar kontot.',
            ),
          ),
        ],
        if (errorMessage != null) ...[
          const SizedBox(height: 12),
          Text(errorMessage!, style: TextStyle(color: errorColor)),
        ],
      ],
    );
  }
}

class _BlockedContent extends StatelessWidget {
  const _BlockedContent({required this.preflight});

  final AccountDeletionPreflight? preflight;

  @override
  Widget build(BuildContext context) {
    final hardBlockers =
        preflight?.hardBlockers ?? preflight?.blockers ?? const [];
    final temporaryBlockers = preflight?.temporaryBlockers ?? const [];
    final archivalNotices = preflight?.archivalNotices ?? const [];
    final informationalNotices = preflight?.informationalNotices ?? const [];
    final blockingItems = hardBlockers.isEmpty
        ? const [
            AccountDeletionBlocker(
              code: 'account_deletion_unavailable',
              surface: 'account',
              severity: 'blocking',
              authority: 'account_deletion_deactivation_contract',
              resolution: 'retry_later',
              message: 'Kontot kan inte raderas automatiskt just nu.',
            ),
          ]
        : hardBlockers;
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const _DialogStatus(
          icon: Icons.info_outline_rounded,
          title: 'Kontot kan inte raderas automatiskt',
          body: 'Vi hittade något som behöver lösas innan radering.',
        ),
        const SizedBox(height: 12),
        _NoticeList(items: blockingItems),
        if (temporaryBlockers.isNotEmpty) ...[
          const SizedBox(height: 12),
          _NoticeList(items: temporaryBlockers),
        ],
        if (archivalNotices.isNotEmpty) ...[
          const SizedBox(height: 12),
          _NoticeList(items: archivalNotices),
        ],
        if (informationalNotices.isNotEmpty) ...[
          const SizedBox(height: 12),
          _NoticeList(items: informationalNotices),
        ],
      ],
    );
  }
}

class _NoticeList extends StatelessWidget {
  const _NoticeList({required this.items});

  final List<AccountDeletionBlocker> items;

  @override
  Widget build(BuildContext context) {
    final messages = _dedupedMessages(items);
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        for (final message in messages) ...[
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Padding(
                padding: EdgeInsets.only(top: 7),
                child: Icon(Icons.circle, size: 8),
              ),
              const SizedBox(width: 10),
              Expanded(child: Text(message)),
            ],
          ),
          const SizedBox(height: 8),
        ],
      ],
    );
  }
}

class _DialogStatus extends StatelessWidget {
  const _DialogStatus({
    required this.icon,
    required this.title,
    required this.body,
    this.loading = false,
  });

  final IconData icon;
  final String title;
  final String body;
  final bool loading;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (loading)
          const SizedBox(
            width: 32,
            height: 32,
            child: CircularProgressIndicator(strokeWidth: 3),
          )
        else
          Icon(icon, size: 34),
        const SizedBox(height: 12),
        Text(title, style: theme.textTheme.titleMedium),
        const SizedBox(height: 8),
        Text(body),
      ],
    );
  }
}

List<String> _dedupedMessages(List<AccountDeletionBlocker> blockers) {
  final seen = <String>{};
  final messages = <String>[];
  for (final blocker in blockers) {
    final message = blocker.message.trim();
    if (message.isEmpty) continue;
    if (seen.add(message)) {
      messages.add(message);
    }
  }
  return List<String>.unmodifiable(messages);
}
