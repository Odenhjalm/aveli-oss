import 'dart:io';

import 'package:aveli/core/bootstrap/cold_start_presentation.dart';
import 'package:aveli/main.dart' show AveliApp;
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

void main() {
  testWidgets(
    'an unmatched deep link reveals its painted error page; an unresolved route cannot',
    (tester) async {
      final presentation = ColdStartPresentation();
      final router = GoRouter(
        initialLocation: '/unmatched-link',
        overridePlatformDefaultLocation: true,
        routes: [
          for (final path in ['/', '/boot'])
            GoRoute(path: path, builder: (_, _) => const SizedBox()),
        ],
        errorBuilder: (_, _) => const Text('Sidan kunde inte hittas'),
      );
      addTearDown(router.dispose);
      addTearDown(presentation.dispose);
      expect(AveliApp.hasStartupDestination(RouteMatchList.empty), isFalse);
      expect(
        AveliApp.hasStartupDestination(
          router.configuration.findMatch(Uri.parse('/boot')),
        ),
        isFalse,
      );
      await tester.pumpWidget(
        ColdStartPresentationScope(
          presentation: presentation,
          child: MaterialApp.router(
            routerConfig: router,
            builder: (_, child) => ColdStartDestinationProbe(
              changes: router.routerDelegate,
              hasDestination: () => AveliApp.hasStartupDestination(
                router.routerDelegate.currentConfiguration,
              ),
              child: child!,
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Sidan kunde inte hittas'), findsOneWidget);
      expect(router.routerDelegate.currentConfiguration.matches, isEmpty);
      expect(presentation.value, isTrue);
    },
  );

  test(
    'native startup mounts a persistent host before initialization and publishes the real tree into it',
    () {
      final source = File('lib/main.dart').readAsStringSync();
      final host = source.indexOf('NativeBootSurface(');
      final firebase = source.indexOf('await initializeAveliFirebase()');
      final app = source.indexOf('final app = ColdStartPresentationScope(');
      final attach = source.indexOf('nativeApplication.value = app;');
      expect(
        host,
        greaterThan(
          source.indexOf('WidgetsFlutterBinding.ensureInitialized()'),
        ),
      );
      expect(host, lessThan(firebase));
      expect(firebase, lessThan(app));
      expect(app, lessThan(attach));
      expect(source, contains('if (kIsWeb) {\n        runApp(app);'));
      expect(source, isNot(contains('runApp(\n        BootGate(')));
      expect(
        source,
        contains('if (nativeBootActive) nativeBootFailed.value = true;'),
      );
    },
  );

  test(
    'native decoration consumes local assets and observes destination presentation',
    () {
      final source = File(
        'lib/core/bootstrap/native_boot_surface.dart',
      ).readAsStringSync();
      expect(source, contains('VideoPlayerController.asset('));
      expect(source, contains('widget.destinationPainted.addListener('));
      expect(source, isNot(contains('VideoPlayerController.network')));
      expect(source, isNot(contains('authControllerProvider')));
      expect(source, isNot(contains('BootBridge.appReady')));
    },
  );
}
