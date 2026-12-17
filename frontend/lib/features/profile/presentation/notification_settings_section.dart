import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/profile/application/notification_preferences_providers.dart';
import 'package:aveli/features/profile/data/notification_preferences_api.dart';
import 'package:aveli/shared/widgets/glass_card.dart';

class NotificationSettingsSection extends ConsumerWidget {
  const NotificationSettingsSection({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final state = ref.watch(notificationPreferencesControllerProvider);
    final surface = state.valueOrNull;
    if (surface == null || !surface.hasTexts || surface.items.isEmpty) {
      return const SizedBox.shrink(
        key: ValueKey<String>('profile-notification-settings-absent'),
      );
    }

    final t = Theme.of(context).textTheme;
    return GlassCard(
      key: const ValueKey<String>('profile-notification-settings'),
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(
            surface.text('profile_notification_preferences.title'),
            style: t.titleMedium?.copyWith(fontWeight: FontWeight.w700),
          ),
          for (final item in surface.items) ...[
            const SizedBox(height: 12),
            _PreferenceTypeTile(surface: surface, item: item),
          ],
          const SizedBox(height: 12),
          Text(
            surface.text('profile_notification_preferences.always_sent'),
            key: const ValueKey<String>(
              'profile-notification-settings-always-sent',
            ),
            style: t.bodySmall?.copyWith(
              color: Theme.of(context).colorScheme.onSurfaceVariant,
            ),
          ),
        ],
      ),
    );
  }
}

class _PreferenceTypeTile extends ConsumerWidget {
  const _PreferenceTypeTile({required this.surface, required this.item});

  final NotificationPreferencesSurface surface;
  final NotificationPreferenceRecord item;

  Future<void> _toggle(
    BuildContext context,
    WidgetRef ref,
    NotificationChannel channel,
    bool enabled,
  ) async {
    try {
      await ref
          .read(notificationPreferencesControllerProvider.notifier)
          .setChannel(type: item.type, channel: channel, enabled: enabled);
    } catch (error, stackTrace) {
      AppFailure.from(error, stackTrace);
      if (!context.mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            surface.text('profile_notification_preferences.update_failed'),
          ),
        ),
      );
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = Theme.of(context).textTheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(
          surface.text('profile_notification_preferences.type.${item.type}'),
          style: t.bodyMedium?.copyWith(fontWeight: FontWeight.w600),
        ),
        if (item.channels.contains('in_app'))
          _ChannelSwitchRow(
            key: ValueKey<String>(
              'notification-preference-${item.type}-in-app',
            ),
            label: surface.text(
              'profile_notification_preferences.channel.in_app',
            ),
            value: item.inAppEnabled,
            onChanged: (enabled) =>
                _toggle(context, ref, NotificationChannel.inApp, enabled),
          ),
        if (item.channels.contains('push'))
          _ChannelSwitchRow(
            key: ValueKey<String>('notification-preference-${item.type}-push'),
            label: surface.text(
              'profile_notification_preferences.channel.push',
            ),
            value: item.pushEnabled,
            onChanged: (enabled) =>
                _toggle(context, ref, NotificationChannel.push, enabled),
          ),
        if (item.channels.contains('email'))
          _ChannelSwitchRow(
            key: ValueKey<String>('notification-preference-${item.type}-email'),
            label: surface.text(
              'profile_notification_preferences.channel.email',
            ),
            value: item.emailEnabled,
            onChanged: (enabled) =>
                _toggle(context, ref, NotificationChannel.email, enabled),
          ),
      ],
    );
  }
}

class _ChannelSwitchRow extends StatelessWidget {
  const _ChannelSwitchRow({
    super.key,
    required this.label,
    required this.value,
    required this.onChanged,
  });

  final String label;
  final bool value;
  final ValueChanged<bool> onChanged;

  @override
  Widget build(BuildContext context) {
    return SwitchListTile.adaptive(
      dense: true,
      contentPadding: EdgeInsets.zero,
      title: Text(label, style: Theme.of(context).textTheme.bodyMedium),
      value: value,
      onChanged: onChanged,
    );
  }
}
