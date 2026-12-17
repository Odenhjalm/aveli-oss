import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/consent/consent_service.dart';

void main() {
  late String script;

  setUpAll(() {
    final shell = File('web/index.html').readAsStringSync();
    final match = RegExp(
      r'<script id="aveli-pixel">([\s\S]*?)</script>',
    ).firstMatch(shell);
    expect(match, isNotNull, reason: 'the pixel bridge script must exist');
    script = match!
        .group(1)!
        .replaceAll(RegExp(r'/\*[\s\S]*?\*/'), '')
        .replaceAll(RegExp(r'^\s*//[^\n]*', multiLine: true), '');
  });

  test('automatic events are off: autoConfig false immediately before init', () {
    expect(
      RegExp(
        r"window\.fbq\('set', 'autoConfig', false, pixelId\);\s*"
        r"window\.fbq\('init', pixelId\);",
      ).hasMatch(script),
      isTrue,
      reason:
          "fbq('set', 'autoConfig', false, id) only takes effect before init; "
          'without it the pixel sends button clicks and page metadata of its '
          'own',
    );
    expect(RegExp(r"window\.fbq\('init'").allMatches(script), hasLength(1));
  });

  test('no automatic PageView on history changes', () {
    final disable = script.indexOf('window.fbq.disablePushState = true;');
    final init = script.indexOf("window.fbq('init'");
    expect(disable, greaterThanOrEqualTo(0));
    expect(disable, lessThan(init));
  });

  test('a grant after a revoke in the same page lifts the revoke', () {
    expect(script, contains('if (state.loaded && !state.revoked) return;'));
    expect(script, contains("window.fbq('consent', 'grant');"));
    expect(script, contains('state.revoked = true;'));
    expect(
      script,
      contains('if (!state.loaded || state.revoked || !window.fbq) {'),
    );
  });

  test('the bridge and ConsentService track the same routes', () {
    final declared = RegExp(
      r'var TRACKED_ROUTES = \[([\s\S]*?)\];',
    ).firstMatch(script);
    expect(declared, isNotNull);
    final routes = RegExp(
      r"'([^']*)'",
    ).allMatches(declared!.group(1)!).map((m) => m.group(1)!).toList();
    expect(routes.toSet(), hasLength(routes.length), reason: 'no duplicates');
    expect(routes.toSet(), ConsentService.trackedRoutePaths);
  });

  test('nothing is sent while the address bar shows an untracked route', () {
    final sendTracked = RegExp(
      r'function sendTracked\([\s\S]*?\n        \}',
    ).firstMatch(script)!.group(0)!;
    expect(
      sendTracked,
      contains('if (!visibleRouteIsTracked()) return false;'),
    );
    expect(
      script,
      contains("if (visibleRouteIsTracked()) defer('PageView', null, null);"),
    );
  });

  test(
    'the allow-list admits no route that carries a person id or a token',
    () {
      for (final path in <String>[
        '/messages/user-123',
        '/invite/secret-token',
        '/teacher/profile/teacher-4',
        '/teacher/learners/learner-9/courses/course-1',
        '/teacher',
        '/studio/classrooms/classroom-1',
        '/admin/users',
        '/profile',
        '/lesson/lesson-1',
        '/offers/',
        '/offers/offer-1/checkout',
        '/diplom/AV-0001',
        '/classrooms/classroom-1',
        '/assessment/assessment-1',
        '/course/',
        '/course/slug/extra',
      ]) {
        expect(ConsentService.isTrackedRoutePath(path), isFalse, reason: path);
      }
      for (final path in <String>[
        '/',
        '/signup',
        '/login',
        '/home',
        '/course/tarot-basics',
        '/offers/offer-1',
        '/checkout/membership',
        '/checkout/return',
        '/success',
      ]) {
        expect(ConsentService.isTrackedRoutePath(path), isTrue, reason: path);
      }
    },
  );
}
