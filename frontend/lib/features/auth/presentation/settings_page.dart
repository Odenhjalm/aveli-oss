import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/routing/app_routes.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/features/ku90/reporter_view.dart';
import 'package:aveli/features/ku90/accounting_downloads.dart';
import 'package:aveli/features/ku90/quarter_exercise_stub.dart'
    if (dart.library.js_interop) 'package:aveli/features/ku90/quarter_exercise_web.dart';
import 'package:aveli/features/account_deletion/presentation/account_deletion_entry.dart';
import 'package:aveli/features/connect/operator/connect_operator_page.dart';
import 'package:aveli/features/connect/member/teacher_seller_settings.dart';
import 'package:aveli/features/payments/presentation/seller_listing_choice.dart';
import 'package:aveli/shared/utils/l10n.dart';
import 'package:aveli/shared/utils/snack.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';

class SettingsPage extends ConsumerWidget {
  const SettingsPage({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final authState = ref.watch(authControllerProvider);
    final profile = authState.profile;
    final l10n = context.l10n;
    final query = GoRouterState.of(context).uri.queryParameters;
    final year = int.tryParse(query['ku90Year'] ?? '');
    final seller = query['ku90Seller'];
    final sessionKey = ref.watch(authSessionScopeProvider).cacheKey;

    return AppScaffold(
      title: l10n.settingsTitle,
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              l10n.settingsAccountTitle,
              style: Theme.of(
                context,
              ).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 12),
            if (profile != null) ...[
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.person_outline_rounded),
                title: Text(profile.displayName ?? profile.email),
                subtitle: Text(profile.email),
              ),
              const SizedBox(height: 12),
              GradientButton.icon(
                onPressed: () => context.goNamed(AppRoute.profile),
                icon: const Icon(Icons.person_outline),
                label: Text(l10n.settingsViewProfile),
              ),
              const SizedBox(height: 12),
              if (ref
                  .watch(appConfigProvider)
                  .accountDeletionFrontendEnabled) ...[
                const AccountDeletionEntry(),
                const SizedBox(height: 12),
              ],
              if (authState.canEnterApp &&
                  year != null &&
                  year >= 2000 &&
                  year <= 9999 &&
                  seller != null &&
                  RegExp(
                    r'^[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}$',
                  ).hasMatch(seller))
                ReporterView(
                  key: ValueKey((sessionKey, year, seller)),
                  year: year,
                  seller: seller,
                ),
              const SellerVisibilityEntry(),
              if (authState.canEnterApp)
                AccountingDownloads(key: ValueKey(sessionKey)),
              if (authState.canEnterApp) const QuarterExerciseEntry(),
              if (authState.canEnterApp) const ConnectOperatorNavigation(),
              if (authState.canEnterApp &&
                  authState.entryState?.role == 'teacher')
                TeacherSellerSettings(
                  key: ValueKey((sessionKey, query['connectOutcome'])),
                  subjectId: profile.id,
                  returned: const {
                    'return',
                    'refresh',
                  }.contains(query['connectOutcome']),
                ),
              OutlinedButton.icon(
                onPressed: () async {
                  await ref.read(authControllerProvider.notifier).logout();
                  if (!context.mounted) return;
                  showSnack(context, context.l10n.settingsLoggedOutSnack);
                  context.goNamed(AppRoute.landing);
                },
                icon: const Icon(Icons.logout_rounded),
                label: Text(l10n.commonLogout),
              ),
            ] else ...[
              Text(l10n.settingsNotLoggedIn),
              const SizedBox(height: 12),
              GradientButton(
                onPressed: () => context.goNamed(AppRoute.login),
                child: Text(l10n.commonLogin),
              ),
            ],
            const SizedBox(height: 24),
            Text(
              l10n.settingsPrivacyTitle,
              style: Theme.of(
                context,
              ).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 12),
            OutlinedButton.icon(
              onPressed: () => context.pushNamed(AppRoute.privacy),
              icon: const Icon(Icons.policy_rounded),
              label: Text(l10n.settingsPrivacyPolicy),
            ),
            const SizedBox(height: 8),
            OutlinedButton.icon(
              onPressed: () => context.pushNamed(AppRoute.terms),
              icon: const Icon(Icons.description_rounded),
              label: Text(l10n.settingsTerms),
            ),
          ],
        ),
      ),
    );
  }
}
