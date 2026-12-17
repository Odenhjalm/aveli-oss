import 'package:aveli/data/models/text_bundle.dart';
import 'package:aveli/features/profile/application/notification_preferences_providers.dart';
import 'package:aveli/features/profile/data/notification_preferences_api.dart';
import 'package:aveli/features/profile/presentation/notification_settings_section.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

const _sectionKey = ValueKey<String>('profile-notification-settings');
const _absentKey = ValueKey<String>('profile-notification-settings-absent');

TextBundle _bundle() {
  return TextBundle.fromResponse(<String, Object?>{
    'bundle_id': 'profile_notification_preferences.v1',
    'locale': 'sv-SE',
    'version': 'catalog_v1',
    'hash': 'sha256:test',
    'texts': <String, Object?>{
      'profile_notification_preferences.title': 'FIXTURE-TITEL',
      'profile_notification_preferences.channel.in_app': 'FIXTURE-INAPP',
      'profile_notification_preferences.channel.push': 'FIXTURE-PUSH',
      'profile_notification_preferences.channel.email': 'FIXTURE-EPOST',
      'profile_notification_preferences.type.lesson_drip': 'FIXTURE-DRIP',
      'profile_notification_preferences.type.purchase': 'FIXTURE-KVITTENS',
      'profile_notification_preferences.type.live_lesson_email':
          'FIXTURE-LIVELEKTION',
      'profile_notification_preferences.type.offers': 'FIXTURE-ERBJUDANDEN',
      'profile_notification_preferences.update_failed': 'FIXTURE-FEL',
      'profile_notification_preferences.always_sent': 'FIXTURE-ALLTID',
    },
  });
}

NotificationPreferencesSurface _surface({
  bool withTexts = true,
  bool emailEnabled = true,
}) {
  return NotificationPreferencesSurface(
    items: [
      const NotificationPreferenceRecord(
        type: 'lesson_drip',
        pushEnabled: true,
        inAppEnabled: true,
        emailEnabled: true,
        channels: ['in_app', 'push'],
      ),
      const NotificationPreferenceRecord(
        type: 'purchase',
        pushEnabled: true,
        inAppEnabled: true,
        emailEnabled: true,
        channels: ['in_app', 'push', 'email'],
      ),
      NotificationPreferenceRecord(
        type: 'live_lesson_email',
        pushEnabled: false,
        inAppEnabled: false,
        emailEnabled: emailEnabled,
        channels: const ['email'],
      ),
      const NotificationPreferenceRecord(
        type: 'offers',
        pushEnabled: false,
        inAppEnabled: false,
        emailEnabled: true,
        channels: ['email'],
      ),
    ],
    textBundles: withTexts ? [_bundle()] : const [],
  );
}

class _FakeApi implements NotificationPreferencesApi {
  _FakeApi(this.surface, {this.failMutations = false});

  final NotificationPreferencesSurface surface;
  final bool failMutations;
  final List<(String, NotificationChannel, bool)> mutations = [];

  @override
  Future<NotificationPreferencesSurface> fetch() async => surface;

  @override
  Future<NotificationPreferenceRecord> setChannel({
    required String type,
    required NotificationChannel channel,
    required bool enabled,
  }) async {
    if (failMutations) {
      throw StateError('mutation refused');
    }
    mutations.add((type, channel, enabled));
    final current = surface.items.firstWhere((item) => item.type == type);
    return NotificationPreferenceRecord(
      type: type,
      pushEnabled: channel == NotificationChannel.push
          ? enabled
          : current.pushEnabled,
      inAppEnabled: channel == NotificationChannel.inApp
          ? enabled
          : current.inAppEnabled,
      emailEnabled: channel == NotificationChannel.email
          ? enabled
          : current.emailEnabled,
      channels: current.channels,
    );
  }
}

SwitchListTile _switchByKey(WidgetTester tester, String key) {
  return tester.widget<SwitchListTile>(
    find.descendant(
      of: find.byKey(ValueKey<String>(key)),
      matching: find.byType(SwitchListTile),
    ),
  );
}

Future<void> _pump(WidgetTester tester, _FakeApi api) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [notificationPreferencesApiProvider.overrideWithValue(api)],
      child: const MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(child: NotificationSettingsSection()),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('renders types and channels from the backend bundle only', (
    tester,
  ) async {
    final api = _FakeApi(_surface());
    await _pump(tester, api);

    expect(find.byKey(_sectionKey), findsOneWidget);
    expect(find.text('FIXTURE-TITEL'), findsOneWidget);

    expect(find.text('FIXTURE-DRIP'), findsOneWidget);
    expect(find.text('FIXTURE-KVITTENS'), findsOneWidget);
    expect(find.text('FIXTURE-LIVELEKTION'), findsOneWidget);
    expect(find.text('FIXTURE-ERBJUDANDEN'), findsOneWidget);
    final dripY = tester.getTopLeft(find.text('FIXTURE-DRIP')).dy;
    final kvittensY = tester.getTopLeft(find.text('FIXTURE-KVITTENS')).dy;
    final liveY = tester.getTopLeft(find.text('FIXTURE-LIVELEKTION')).dy;
    final erbjudandenY = tester.getTopLeft(find.text('FIXTURE-ERBJUDANDEN')).dy;
    expect(dripY, lessThan(kvittensY));
    expect(kvittensY, lessThan(liveY));
    expect(liveY, lessThan(erbjudandenY));

    expect(find.byType(SwitchListTile), findsNWidgets(7));
    expect(find.text('FIXTURE-INAPP'), findsNWidgets(2));
    expect(find.text('FIXTURE-PUSH'), findsNWidgets(2));
    expect(find.text('FIXTURE-EPOST'), findsNWidgets(3));
    expect(
      find.byKey(
        const ValueKey<String>('notification-preference-purchase-email'),
      ),
      findsOneWidget,
    );
    expect(find.text('FIXTURE-ALLTID'), findsOneWidget);
    expect(
      find.byKey(
        const ValueKey<String>('notification-preference-lesson_drip-email'),
      ),
      findsNothing,
    );
    expect(
      find.byKey(
        const ValueKey<String>(
          'notification-preference-live_lesson_email-in-app',
        ),
      ),
      findsNothing,
    );
    expect(
      find.byKey(
        const ValueKey<String>(
          'notification-preference-live_lesson_email-push',
        ),
      ),
      findsNothing,
    );

    final emailSwitch = _switchByKey(
      tester,
      'notification-preference-live_lesson_email-email',
    );
    expect(emailSwitch.value, isTrue);

    final offersSwitch = _switchByKey(
      tester,
      'notification-preference-offers-email',
    );
    expect(offersSwitch.value, isTrue);
    expect(
      find.byKey(
        const ValueKey<String>(
          'notification-preference-intro_offer_email-email',
        ),
      ),
      findsNothing,
    );
    expect(
      find.byKey(
        const ValueKey<String>(
          'notification-preference-teacher_offer_campaign-email',
        ),
      ),
      findsNothing,
    );
  });

  testWidgets('the retired types never appear on the surface', (tester) async {
    final api = _FakeApi(_surface());
    await _pump(tester, api);

    expect(
      find.byKey(
        const ValueKey<String>('notification-preference-message-in-app'),
      ),
      findsNothing,
    );
    expect(
      find.byKey(
        const ValueKey<String>(
          'notification-preference-course_withdrawn-in-app',
        ),
      ),
      findsNothing,
    );
    expect(
      find.byKey(
        const ValueKey<String>(
          'notification-preference-classroom_teacher_intent-in-app',
        ),
      ),
      findsNothing,
    );
    expect(
      find.byKey(
        const ValueKey<String>(
          'notification-preference-intro_offer_email-email',
        ),
      ),
      findsNothing,
    );
    expect(
      find.byKey(
        const ValueKey<String>(
          'notification-preference-teacher_offer_campaign-email',
        ),
      ),
      findsNothing,
    );
  });

  testWidgets('is absent without the text bundle — no invented copy', (
    tester,
  ) async {
    final api = _FakeApi(_surface(withTexts: false));
    await _pump(tester, api);

    expect(find.byKey(_sectionKey), findsNothing);
    expect(find.byKey(_absentKey), findsOneWidget);
    expect(find.byType(SwitchListTile), findsNothing);
  });

  testWidgets('toggling email PATCHes that channel and reflects the answer', (
    tester,
  ) async {
    final api = _FakeApi(_surface());
    await _pump(tester, api);

    await tester.tap(
      find.byKey(
        const ValueKey<String>(
          'notification-preference-live_lesson_email-email',
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(api.mutations, [
      ('live_lesson_email', NotificationChannel.email, false),
    ]);
    final emailSwitch = _switchByKey(
      tester,
      'notification-preference-live_lesson_email-email',
    );
    expect(emailSwitch.value, isFalse);
  });

  testWidgets('toggling the offers row PATCHes the row id itself', (
    tester,
  ) async {
    final api = _FakeApi(_surface());
    await _pump(tester, api);

    await tester.tap(
      find.byKey(
        const ValueKey<String>('notification-preference-offers-email'),
      ),
    );
    await tester.pumpAndSettle();

    expect(api.mutations, [('offers', NotificationChannel.email, false)]);
    final offersSwitch = _switchByKey(
      tester,
      'notification-preference-offers-email',
    );
    expect(offersSwitch.value, isFalse);
  });

  testWidgets('toggling e-mail on Kvittens PATCHes the purchase row', (
    tester,
  ) async {
    final api = _FakeApi(_surface());
    await _pump(tester, api);

    await tester.tap(
      find.byKey(
        const ValueKey<String>('notification-preference-purchase-email'),
      ),
    );
    await tester.pumpAndSettle();

    expect(api.mutations, [('purchase', NotificationChannel.email, false)]);
    expect(
      _switchByKey(tester, 'notification-preference-purchase-email').value,
      isFalse,
    );
    expect(
      _switchByKey(tester, 'notification-preference-purchase-push').value,
      isTrue,
    );
    expect(
      _switchByKey(tester, 'notification-preference-purchase-in-app').value,
      isTrue,
    );
  });

  testWidgets('a failed write on Kvittens e-mail moves nothing', (
    tester,
  ) async {
    final api = _FakeApi(_surface(), failMutations: true);
    await _pump(tester, api);

    await tester.tap(
      find.byKey(
        const ValueKey<String>('notification-preference-purchase-email'),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('FIXTURE-FEL'), findsOneWidget);
    expect(
      _switchByKey(tester, 'notification-preference-purchase-email').value,
      isTrue,
    );
    expect(api.mutations, isEmpty);
  });

  testWidgets('a failed mutation shows the catalog error and moves nothing', (
    tester,
  ) async {
    final api = _FakeApi(_surface(), failMutations: true);
    await _pump(tester, api);

    await tester.tap(
      find.byKey(
        const ValueKey<String>(
          'notification-preference-live_lesson_email-email',
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('FIXTURE-FEL'), findsOneWidget);
    final emailSwitch = _switchByKey(
      tester,
      'notification-preference-live_lesson_email-email',
    );
    expect(emailSwitch.value, isTrue);
  });
}
