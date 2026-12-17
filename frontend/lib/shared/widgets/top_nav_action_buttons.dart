import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/features/auth/application/user_access_provider.dart';
import 'package:aveli/features/payments/data/teacher_session_providers.dart';
import 'package:aveli/shared/navigation/app_chrome_navigation.dart';

class TopNavActionButtons extends ConsumerWidget {
  const TopNavActionButtons({super.key, this.iconColor});

  final Color? iconColor;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final access = ref.watch(userAccessProvider);
    final releasePolicy = ref.watch(learnerReleaseUiPolicyProvider);
    final color = iconColor ?? Theme.of(context).colorScheme.onSurface;
    final bookingOpen =
        access.canEnterApp &&
        (ref.watch(bookingEntryOpenProvider).asData?.value ?? false);
    final items =
        AppChromeNavigation.visibleActions(
              access.canEnterApp
                  ? AppChromeNavigation.authenticatedPrimaryActions
                  : AppChromeNavigation.publicPrimaryActions,
              access,
              bookingOpen: bookingOpen,
            )
            .where((item) {
              if (!releasePolicy.hideTeacherStudioAdminEconomy) return true;
              return item != AppChromeNavItem.teacherCommunication &&
                  item != AppChromeNavItem.mediaControl;
            })
            .toList(growable: false);

    return Wrap(
      spacing: 0,
      runSpacing: 0,
      alignment: WrapAlignment.end,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        for (final item in items)
          AppChromeNavIconButton(item: item, color: color),
      ],
    );
  }
}
