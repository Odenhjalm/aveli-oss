import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/consent/consent_banner.dart';
import 'package:aveli/core/consent/consent_banner_copy.dart';
import 'package:aveli/core/consent/consent_service.dart';
import 'package:aveli/core/consent/consent_storage.dart';

class _CountingBridge implements MetaPixelBridge {
  final List<String> loads = <String>[];
  int trackCalls = 0;

  @override
  void load(String pixelId) => loads.add(pixelId);

  int flushes = 0;

  @override
  MetaPixelDispatch track(
    String eventName,
    Map<String, Object?> params, {
    String? eventId,
  }) {
    trackCalls++;
    return MetaPixelDispatch.sent;
  }

  @override
  void flush() => flushes++;

  @override
  bool get isLoaded => loads.isNotEmpty;

  Map<String, String?>? clickIdsValue;

  @override
  Map<String, String?>? clickIds() => clickIdsValue;

  @override
  void revoke() {}
}

class _MemoryConsentStorage extends ConsentStorage {
  _MemoryConsentStorage();

  final Map<String, String> choices = <String, String>{};
  final Map<String, String> versions = <String, String>{};
  final Map<String, String> registrationEventIds = <String, String>{};
  Set<String> trackedOrders = <String>{};

  static String _scope(String? accountId) =>
      (accountId == null || accountId.isEmpty) ? '' : accountId;

  String? get choice => choices[''];

  set choice(String? value) {
    if (value == null) {
      choices.remove('');
    } else {
      choices[''] = value;
    }
  }

  String? get version => versions[''];

  set version(String? value) {
    if (value == null) {
      versions.remove('');
    } else {
      versions[''] = value;
    }
  }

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
  Future<Set<String>> readTrackedOrders() async => Set.of(trackedOrders);

  @override
  Future<void> writeTrackedOrders(Set<String> orderIds) async {
    trackedOrders = Set.of(orderIds);
  }

  @override
  Future<String?> readRegistrationEventId({required String accountId}) async =>
      registrationEventIds[accountId];

  @override
  Future<void> writeRegistrationEventId({
    required String accountId,
    required String eventId,
  }) async {
    registrationEventIds[accountId] = eventId;
  }
}

Future<void> _pumpBanner(
  WidgetTester tester, {
  required _CountingBridge bridge,
  required _MemoryConsentStorage storage,
  String pixelId = 'px-test',
}) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        consentServiceProvider.overrideWith(
          (ref) => ConsentService(
            bridge: bridge,
            storage: storage,
            pixelId: pixelId,
          ),
        ),
      ],
      child: const MaterialApp(home: Scaffold(body: ConsentBanner())),
    ),
  );
  await tester.pump();
}

void main() {
  for (final size in <Size>[const Size(320, 568), const Size(800, 320)]) {
    testWidgets('both consent choices remain reachable at $size', (
      tester,
    ) async {
      await tester.binding.setSurfaceSize(size);
      addTearDown(() => tester.binding.setSurfaceSize(null));
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      await _pumpBanner(tester, bridge: bridge, storage: storage);

      expect(tester.takeException(), isNull);
      final decline = find.byKey(const ValueKey('consent-banner-decline'));
      final accept = find.byKey(const ValueKey('consent-banner-accept'));
      expect(decline.hitTestable(), findsOneWidget);
      expect(accept.hitTestable(), findsOneWidget);
      expect(tester.getSize(decline), tester.getSize(accept));
      final scrollable = find.descendant(
        of: find.byType(ConsentBanner),
        matching: find.byType(Scrollable),
      );
      final position = tester.state<ScrollableState>(scrollable).position;
      expect(position.maxScrollExtent, greaterThan(0));
      await tester.drag(
        find.byType(SingleChildScrollView),
        const Offset(0, -240),
      );
      await tester.pumpAndSettle();
      expect(position.pixels, greaterThan(0));
      expect(decline.hitTestable(), findsOneWidget);
      expect(accept.hitTestable(), findsOneWidget);
      await tester.tap(decline);
      await tester.pump();
      expect(storage.choice, 'declined');
      expect(bridge.loads, isEmpty);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('unset shows the banner with both equal choices', (tester) async {
    final bridge = _CountingBridge();
    final storage = _MemoryConsentStorage();
    await _pumpBanner(tester, bridge: bridge, storage: storage);

    expect(find.byKey(const ValueKey('consent-banner')), findsOneWidget);
    expect(find.text(consentBannerTitle), findsOneWidget);
    expect(find.text(consentBannerBody), findsOneWidget);
    expect(
      consentBannerBody,
      contains('din e-postadress och ditt konto-id i hashad form'),
    );
    expect(ConsentService.consentVersion, 4);
    expect(
      find.byKey(const ValueKey('consent-banner-decline')),
      findsOneWidget,
    );
    expect(find.byKey(const ValueKey('consent-banner-accept')), findsOneWidget);
    expect(
      find.byKey(const ValueKey('consent-banner-privacy')),
      findsOneWidget,
    );
    expect(bridge.loads, isEmpty);
  });

  testWidgets('without a pixel ID the banner never exists', (tester) async {
    final bridge = _CountingBridge();
    final storage = _MemoryConsentStorage();
    await _pumpBanner(tester, bridge: bridge, storage: storage, pixelId: '');

    expect(find.byKey(const ValueKey('consent-banner')), findsNothing);
    expect(bridge.loads, isEmpty);
  });

  testWidgets('declining hides the banner and it never returns', (
    tester,
  ) async {
    final bridge = _CountingBridge();
    final storage = _MemoryConsentStorage();
    await _pumpBanner(tester, bridge: bridge, storage: storage);

    await tester.tap(find.byKey(const ValueKey('consent-banner-decline')));
    await tester.pump();

    expect(find.byKey(const ValueKey('consent-banner')), findsNothing);
    expect(storage.choice, 'declined');
    expect(bridge.loads, isEmpty);

    final restartBridge = _CountingBridge();
    await tester.pumpWidget(const SizedBox.shrink());
    await _pumpBanner(tester, bridge: restartBridge, storage: storage);

    expect(find.byKey(const ValueKey('consent-banner')), findsNothing);
    expect(restartBridge.loads, isEmpty);
  });

  testWidgets('accepting hides the banner and loads the pixel once', (
    tester,
  ) async {
    final bridge = _CountingBridge();
    final storage = _MemoryConsentStorage();
    await _pumpBanner(tester, bridge: bridge, storage: storage);

    await tester.tap(find.byKey(const ValueKey('consent-banner-accept')));
    await tester.pump();

    expect(find.byKey(const ValueKey('consent-banner')), findsNothing);
    expect(storage.choice, 'granted');
    expect(bridge.loads, ['px-test']);
  });
}
