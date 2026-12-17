import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/consent/consent_banner_copy.dart';
import 'package:aveli/core/consent/consent_service.dart';
import 'package:aveli/core/consent/consent_storage.dart';
import 'package:aveli/features/profile/presentation/consent_settings_section.dart';

class _CountingBridge implements MetaPixelBridge {
  final List<String> loads = <String>[];
  int revokes = 0;

  @override
  void load(String pixelId) => loads.add(pixelId);

  @override
  MetaPixelDispatch track(
    String eventName,
    Map<String, Object?> params, {
    String? eventId,
  }) => MetaPixelDispatch.sent;

  @override
  void flush() {}

  @override
  bool get isLoaded => loads.isNotEmpty;

  @override
  void revoke() => revokes++;

  @override
  Map<String, String?>? clickIds() => null;
}

class _MemoryConsentStorage extends ConsentStorage {
  final Map<String, String> choices = <String, String>{};
  final Map<String, String> versions = <String, String>{};

  static String _scope(String? accountId) =>
      (accountId == null || accountId.isEmpty) ? '' : accountId;

  @override
  Future<String?> readChoice({String? accountId}) async =>
      choices[_scope(accountId)];

  @override
  Future<String?> readVersion({String? accountId}) async =>
      versions[_scope(accountId)];

  @override
  Future<void> writeChoice({
    required String choice,
    required int version,
    String? accountId,
  }) async {
    choices[_scope(accountId)] = choice;
    versions[_scope(accountId)] = '$version';
  }

  @override
  Future<void> clearChoice({String? accountId}) async {
    choices.remove(_scope(accountId));
    versions.remove(_scope(accountId));
  }

  @override
  Future<String?> readRegistrationEventId({required String accountId}) async =>
      null;
}

Future<ConsentService> _pumpSection(
  WidgetTester tester, {
  required _CountingBridge bridge,
  required _MemoryConsentStorage storage,
}) async {
  final service = ConsentService(
    bridge: bridge,
    storage: storage,
    pixelId: 'px-test',
  );
  await service.hydrate();
  await tester.pumpWidget(
    ProviderScope(
      overrides: [consentServiceProvider.overrideWith((ref) => service)],
      child: MaterialApp(
        theme: ThemeData(splashFactory: NoSplash.splashFactory),
        home: const Scaffold(
          body: SingleChildScrollView(child: ConsentSettingsSection()),
        ),
      ),
    ),
  );
  await tester.pump();
  return service;
}

void main() {
  testWidgets('the profile row shows the banner\'s own words', (tester) async {
    await _pumpSection(
      tester,
      bridge: _CountingBridge(),
      storage: _MemoryConsentStorage(),
    );

    expect(find.text('Cookies och spårning'), findsOneWidget);
    expect(find.text(consentBannerTitle), findsOneWidget);
    expect(find.text(consentBannerBody), findsOneWidget);
    expect(
      find.textContaining('Metas pixel mäter hur våra annonser fungerar'),
      findsNothing,
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets('switching on grants the version the text describes', (
    tester,
  ) async {
    final bridge = _CountingBridge();
    final storage = _MemoryConsentStorage();
    final service = await _pumpSection(
      tester,
      bridge: bridge,
      storage: storage,
    );

    await tester.tap(find.byKey(const ValueKey('profile-consent-toggle')));
    await tester.pump();

    expect(service.state.choice, MarketingConsentChoice.granted);
    expect(storage.versions[''], '${ConsentService.consentVersion}');
    expect(bridge.loads, ['px-test']);
    expect(find.text('Annonsmätning: på'), findsOneWidget);
  });
}
