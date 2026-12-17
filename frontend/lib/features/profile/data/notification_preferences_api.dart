import 'package:flutter/foundation.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/data/models/text_bundle.dart';

@immutable
class NotificationPreferenceRecord {
  const NotificationPreferenceRecord({
    required this.type,
    required this.pushEnabled,
    required this.inAppEnabled,
    required this.emailEnabled,
    required this.channels,
  });

  final String type;
  final bool pushEnabled;
  final bool inAppEnabled;
  final bool emailEnabled;

  final List<String> channels;

  factory NotificationPreferenceRecord.fromJson(Map<String, dynamic> json) {
    final type = json['type'];
    final pushEnabled = json['push_enabled'];
    final inAppEnabled = json['in_app_enabled'];
    final emailEnabled = json['email_enabled'];
    final channelsPayload = json['channels'];
    if (type is! String || type.isEmpty) {
      throw StateError('notification preference is missing type');
    }
    if (pushEnabled is! bool || inAppEnabled is! bool || emailEnabled is! bool) {
      throw StateError('notification preference $type is missing channel flags');
    }
    if (channelsPayload is! List || channelsPayload.isEmpty) {
      throw StateError('notification preference $type is missing channels');
    }
    return NotificationPreferenceRecord(
      type: type,
      pushEnabled: pushEnabled,
      inAppEnabled: inAppEnabled,
      emailEnabled: emailEnabled,
      channels: List<String>.unmodifiable(
        channelsPayload.map((channel) => channel.toString()),
      ),
    );
  }
}

enum NotificationChannel { inApp, push, email }

@immutable
class NotificationPreferencesSurface {
  const NotificationPreferencesSurface({
    required this.items,
    required this.textBundles,
  });

  final List<NotificationPreferenceRecord> items;
  final List<TextBundle> textBundles;

  bool get hasTexts => textBundles.isNotEmpty;

  String text(String textId) => resolveText(textId, textBundles);
}

class NotificationPreferencesApi {
  NotificationPreferencesApi(ApiClient client) : _client = client;

  final ApiClient _client;

  Future<NotificationPreferencesSurface> fetch() async {
    final data = await _client.get<Map<String, dynamic>>(
      ApiPaths.notificationPreferences,
    );
    final itemsPayload = data['items'];
    if (itemsPayload is! List) {
      throw StateError('notification preferences items must be a list');
    }
    final items = <NotificationPreferenceRecord>[
      for (final item in itemsPayload)
        NotificationPreferenceRecord.fromJson(
          (item as Map).cast<String, dynamic>(),
        ),
    ];
    final bundlesPayload = data['text_bundles'];
    final textBundles = bundlesPayload is List && bundlesPayload.isNotEmpty
        ? parseTextBundles(
            bundlesPayload,
            label: 'notification_preferences',
          )
        : const <TextBundle>[];
    return NotificationPreferencesSurface(
      items: List<NotificationPreferenceRecord>.unmodifiable(items),
      textBundles: textBundles,
    );
  }

  Future<NotificationPreferenceRecord> setChannel({
    required String type,
    required NotificationChannel channel,
    required bool enabled,
  }) async {
    final field = switch (channel) {
      NotificationChannel.inApp => 'in_app_enabled',
      NotificationChannel.push => 'push_enabled',
      NotificationChannel.email => 'email_enabled',
    };
    final response = await _client.raw.patch<Map<String, dynamic>>(
      ApiPaths.notificationPreference(type),
      data: <String, dynamic>{field: enabled},
    );
    final data = response.data;
    if (data == null) {
      throw StateError('notification preference update returned no payload');
    }
    return NotificationPreferenceRecord.fromJson(data);
  }
}
