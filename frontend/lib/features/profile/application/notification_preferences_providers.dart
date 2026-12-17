import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/features/profile/data/notification_preferences_api.dart';

final notificationPreferencesApiProvider = Provider<NotificationPreferencesApi>(
  (ref) {
    final client = ref.watch(apiClientProvider);
    return NotificationPreferencesApi(client);
  },
);

class NotificationPreferencesController
    extends AutoDisposeAsyncNotifier<NotificationPreferencesSurface> {
  @override
  Future<NotificationPreferencesSurface> build() {
    return ref.watch(notificationPreferencesApiProvider).fetch();
  }

  Future<void> setChannel({
    required String type,
    required NotificationChannel channel,
    required bool enabled,
  }) async {
    final current = state.valueOrNull;
    if (current == null) return;
    final updated = await ref
        .read(notificationPreferencesApiProvider)
        .setChannel(type: type, channel: channel, enabled: enabled);
    final latest = state.valueOrNull ?? current;
    state = AsyncData(
      NotificationPreferencesSurface(
        items: List.unmodifiable([
          for (final item in latest.items)
            if (item.type == updated.type) updated else item,
        ]),
        textBundles: latest.textBundles,
      ),
    );
  }
}

final notificationPreferencesControllerProvider = AsyncNotifierProvider
    .autoDispose<
      NotificationPreferencesController,
      NotificationPreferencesSurface
    >(NotificationPreferencesController.new);
