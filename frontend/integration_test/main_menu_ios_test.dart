import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:aveli/core/routing/app_router.dart';
import 'package:aveli/features/auth/presentation/login_page.dart';
import 'package:aveli/main.dart' show AveliApp;
import 'package:aveli/shared/widgets/gradient_button.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:url_launcher_platform_interface/link.dart' show LinkDelegate;
import 'package:url_launcher_platform_interface/url_launcher_platform_interface.dart';

import 'main_menu_runtime_app.dart' as app;

final _trigger = find.byElementPredicate(
  (element) =>
      element.widget.key == const ValueKey('aveli-main-menu-button') &&
      ModalRoute.of(element)?.isCurrent == true,
);
Finder _row(String id) => find.byKey(ValueKey('aveli-main-menu-$id'));

Future<void> _until(
  WidgetTester tester,
  bool Function() ready,
  String description,
) async {
  final deadline = DateTime.now().add(const Duration(seconds: 45));
  while (!ready() && DateTime.now().isBefore(deadline)) {
    await tester.pump(const Duration(milliseconds: 150));
  }
  expect(ready(), isTrue, reason: description);
}

Future<void> _choose(WidgetTester tester, String id) async {
  await _until(
    tester,
    () => _trigger.hitTestable().evaluate().isNotEmpty,
    'Meny före $id',
  );
  await tester.tap(_trigger.hitTestable().last);
  final row = _row(id);
  await _until(tester, () => row.evaluate().isNotEmpty, 'Menyrad $id');
  await tester.ensureVisible(row);
  await _until(
    tester,
    () => row.hitTestable().evaluate().isNotEmpty,
    'Tryckbar rad $id',
  );
  await tester.tap(row);
}

class _ObservedLauncher extends UrlLauncherPlatform {
  _ObservedLauncher(this.native);
  final UrlLauncherPlatform native;
  final receipt = Completer<(String, PreferredLaunchMode, bool)>();

  @override
  LinkDelegate? get linkDelegate => native.linkDelegate;

  @override
  Future<bool> launchUrl(String url, LaunchOptions options) async {
    try {
      final ok = await native.launchUrl(url, options);
      receipt.complete((url, options.mode, ok));
      return ok;
    } catch (error, stack) {
      receipt.completeError(error, stack);
      rethrow;
    }
  }
}

Future<void> _checkSafari(
  WidgetTester tester,
  String id,
  String expectedUrl,
) async {
  final native = UrlLauncherPlatform.instance;
  final observed = _ObservedLauncher(native);
  UrlLauncherPlatform.instance = observed;
  try {
    await _choose(tester, id);
    final result = await observed.receipt.future.timeout(
      const Duration(minutes: 3),
    );
    expect(result, (expectedUrl, PreferredLaunchMode.inAppBrowserView, true));
    debugPrint('MENU_IOS_E2E $id $expectedUrl Safari initial load OK');
    try {
      final bytes = await IntegrationTestWidgetsFlutterBinding.instance
          .takeScreenshot('aveli-main-menu-$id')
          .timeout(const Duration(seconds: 10));
      await File(
        '${Directory.systemTemp.path}/aveli-main-menu-$id.png',
      ).writeAsBytes(bytes, flush: true);
    } catch (error) {
      debugPrint('Safari screenshot unavailable: $error');
    }
  } finally {
    UrlLauncherPlatform.instance = native;
    await native.closeWebView().timeout(const Duration(seconds: 10));
    await tester.pump(const Duration(milliseconds: 500));
  }
}

void main() {
  final binding = IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  testWidgets(
    'iOS navigates all eight menu options and completes personal sign-in',
    (tester) async {
      expect(
        Platform.isIOS,
        isTrue,
        reason: 'Run flutter test with -d and the iOS simulator ID.',
      );
      app.main();
      await _until(
        tester,
        () => find.byType(AveliApp).evaluate().isNotEmpty,
        'AveliApp har startat',
      );
      final container = ProviderScope.containerOf(
        tester.element(find.byType(AveliApp)),
        listen: false,
      );
      final router = container.read(appRouterProvider);
      router.go('/landing');
      await _until(
        tester,
        () => _trigger.evaluate().isNotEmpty,
        'Publik landning',
      );
      final decline = find.byKey(const ValueKey('consent-banner-decline'));
      if (decline.evaluate().isNotEmpty) {
        await tester.ensureVisible(decline);
        await tester.tap(decline);
      }

      final evidence = File(
        '${Directory.systemTemp.path}/aveli-main-menu-ios.json',
      );
      final checks = <String, String>{};
      Future<void> record(String path, String result) async {
        checks[path] = result;
        await evidence.writeAsString(jsonEncode(checks), flush: true);
      }

      await evidence.writeAsString('{}', flush: true);
      await _until(
        tester,
        () => _trigger.hitTestable().evaluate().isNotEmpty,
        'Tryckbar meny',
      );
      await tester.tap(_trigger);
      await _until(
        tester,
        () => _row('intro').hitTestable().evaluate().isNotEmpty,
        'Öppen meny',
      );
      await tester.pump(const Duration(milliseconds: 250));
      try {
        final bytes = await binding
            .takeScreenshot('aveli-main-menu-ios')
            .timeout(const Duration(seconds: 10));
        await File(
          '${Directory.systemTemp.path}/aveli-main-menu-ios.png',
        ).writeAsBytes(bytes, flush: true);
      } catch (error) {
        debugPrint('MENU_IOS_E2E screenshot unavailable: $error');
      }
      await tester.binding.handlePopRoute();

      final safariFailures = <String>[];
      for (final (id, url) in [
        ('about', 'https://studio.example.invalid/about-2/'),
        ('contact', 'https://studio.example.invalid/contact/'),
      ]) {
        try {
          await _checkSafari(tester, id, url);
          await record(url, 'Safari initial load');
        } catch (error) {
          await record(url, 'Safari did not confirm load: $error');
          safariFailures.add('$id: $error');
        }
      }

      Future<void> verifyScreen(String path, String content) async {
        final text = find.textContaining(content, findRichText: true);
        await _until(
          tester,
          () =>
              router.state.uri.toString() == path && text.evaluate().isNotEmpty,
          '$path ska visa $content',
        );
        await tester.ensureVisible(text.first);
        await _until(
          tester,
          () => text.first.hitTestable().evaluate().isNotEmpty,
          'Synligt innehåll på $path',
        );
        debugPrint('MENU_IOS_E2E $path $content OK');
        await record(path, content);
      }

      for (final (id, path, content) in [
        ('intro', '/journey?section=intro', 'Menytestets introkurs'),
        (
          'education',
          '/journey?section=education',
          'Menytestets utbildningsväg',
        ),
        ('offers', '/journey?section=offers', 'Menytestets paketerbjudande'),
        ('quality', '/kvalitetssakring', 'underlag för kursgranskning'),
      ]) {
        await _choose(tester, id);
        await verifyScreen(path, content);
      }

      final loginPage = find.byElementPredicate(
        (element) =>
            element.widget is LoginPage &&
            ModalRoute.of(element)?.isCurrent == true,
      );
      final fields = find.descendant(
        of: loginPage,
        matching: find.byType(TextFormField),
      );
      await _choose(tester, 'rooms');
      await _until(
        tester,
        () =>
            router.state.uri.path == '/login' &&
            router.state.uri.queryParameters['redirect'] ==
                '/home?section=classrooms',
        'Klassrum kräver inloggning',
      );
      await _until(
        tester,
        () => fields.hitTestable().evaluate().length == 2,
        'Aktiv inloggning visar båda fälten',
      );
      await tester.pump(const Duration(milliseconds: 550));
      await tester.binding.handlePopRoute();
      await verifyScreen('/kvalitetssakring', 'underlag för kursgranskning');
      await record('system-back-from-classroom-login', '/kvalitetssakring');
      await _choose(tester, 'owned');
      await _until(
        tester,
        () =>
            router.state.uri.path == '/login' &&
            router.state.uri.queryParameters['redirect'] ==
                '/home?section=my-courses',
        'Mina kurser kräver inloggning',
      );
      await _until(
        tester,
        () => fields.evaluate().length == 2,
        'Inloggningsformulär',
      );
      await tester.pump(const Duration(milliseconds: 550));
      if (!tester.testTextInput.isRegistered) {
        tester.testTextInput.register();
        addTearDown(tester.testTextInput.unregister);
      }
      for (final (field, value) in [
        (fields.first, 'demo-768a09f@example.invalid'),
        (fields.last, 'lokal-fixture'),
      ]) {
        await tester.ensureVisible(field);
        await tester.showKeyboard(field);
        await tester.pump(const Duration(milliseconds: 180));
        await tester.enterText(field, value);
        await tester.pump(const Duration(milliseconds: 180));
      }
      final values = tester
          .widgetList<EditableText>(
            find.descendant(of: loginPage, matching: find.byType(EditableText)),
          )
          .map((field) => field.controller.text)
          .toList();
      expect(values, ['demo-768a09f@example.invalid', 'lokal-fixture']);
      final submit = find.descendant(
        of: loginPage,
        matching: find.byType(GradientButton),
      );
      await tester.ensureVisible(submit);
      await _until(
        tester,
        () => submit.hitTestable().evaluate().length == 1,
        'Inloggningsknappen är synlig',
      );
      await tester.tap(submit.hitTestable());
      await verifyScreen('/home?section=my-courses', 'Menytestets kursdel');
      await _choose(tester, 'rooms');
      await verifyScreen('/home?section=classrooms', 'Menytestets klassrum');
      expect(safariFailures, isEmpty);
      await tester.tap(_trigger.hitTestable().last);
      await _until(
        tester,
        () => _row('intro').hitTestable().evaluate().isNotEmpty,
        'Menyn kan öppnas igen efter Safari',
      );
    },
    timeout: const Timeout(Duration(minutes: 8)),
  );
}
