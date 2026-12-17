import 'dart:async';
import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/core/consent/campaign_attribution.dart';
import 'package:aveli/core/consent/campaign_attribution_bridge.dart';
import 'package:aveli/core/consent/consent_service.dart';

class Bridge extends CampaignAttributionBridge {
  Map<String, Object?>? payload = {
    'token': 'test-capability',
    'consent_version': ConsentService.consentVersion,
  };
  @override
  Map<String, Object?>? grant() => payload;
  @override
  String? clear() {
    final token = payload?['token'] as String?;
    payload = null;
    return token;
  }
}

void main() {
  test(
    'no registration without consent and arrival precedes registration',
    () async {
      final calls = <String>[];
      final arrival = Completer<void>();
      final service = CampaignAttribution(
        bridge: Bridge(),
        post: (p, b) async {
          calls.add(p);
          if (p.endsWith('-visit')) await arrival.future;
        },
        delete: (p, b) async {},
      );
      await service.register();
      expect(calls, isEmpty);
      service.grant();
      service.grant();
      final registration = service.register();
      expect(calls, ['/api/marketing/attribution-visit']);
      arrival.complete();
      await registration;
      expect(calls.last, '/api/marketing/attribution-registration');
      expect(calls.length, 2);
    },
  );
  test(
    'withdrawal prevents pending registration and sends deletion capability',
    () async {
      final calls = <String>[];
      final arrival = Completer<void>();
      final service = CampaignAttribution(
        bridge: Bridge(),
        post: (p, b) async {
          calls.add(p);
          await arrival.future;
        },
        delete: (p, b) async {
          expect(b['token'], 'test-capability');
          calls.add(p);
        },
      );
      service.grant();
      final registration = service.register();
      await service.revoke();
      arrival.complete();
      await registration;
      expect(calls, [
        '/api/marketing/attribution-visit',
        '/api/marketing/attribution',
      ]);
    },
  );
  test(
    'logout clears pending registration without retaining capability',
    () async {
      final calls = <String>[];
      final arrival = Completer<void>();
      final service = CampaignAttribution(
        bridge: Bridge(),
        post: (p, b) async {
          calls.add(p);
          await arrival.future;
        },
        delete: (p, b) async {},
      );
      service.grant();
      final registration = service.register();
      service.clear();
      arrival.complete();
      await registration;
      await service.register();
      expect(calls.length, 1);
    },
  );
  test('registration carries the current consent version', () async {
    final bodies = <String, Map<String, Object?>>{};
    final service = CampaignAttribution(
      bridge: Bridge(),
      post: (p, b) async => bodies[p] = b,
      delete: (p, b) async {},
    );
    service.grant();
    await service.register();
    expect(bodies['/api/marketing/attribution-registration'], {
      'token': 'test-capability',
      'consent_version': ConsentService.consentVersion,
    });
  });
  test('the web shell mints flows under the same consent version', () {
    final shell = File('web/index.html').readAsStringSync();
    final script = RegExp(
      r'<script id="aveli-attribution">([\s\S]*?)</script>',
    ).firstMatch(shell)!.group(1)!;
    final declared = RegExp(
      r'var consentVersion = (\d+);',
    ).allMatches(script).toList();
    expect(declared, hasLength(1));
    expect(int.parse(declared.single.group(1)!), ConsentService.consentVersion);
    expect(script, isNot(contains('consent_version: 3')));
    expect(script, isNot(contains('consent_version === 3')));
  });
}
