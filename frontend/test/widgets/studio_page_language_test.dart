import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/studio/application/studio_providers.dart';
import 'package:aveli/features/studio/data/studio_repository.dart';
import 'package:aveli/features/studio/presentation/studio_page.dart';

import '../features/widget_screenshots/iphone_widget_screenshot_test_helpers.dart';

void main() {
  late HttpOverrides? previousHttpOverrides;

  setUpAll(() {
    previousHttpOverrides = HttpOverrides.current;
    HttpOverrides.global = TestImageHttpOverrides();
  });

  tearDownAll(() {
    HttpOverrides.global = previousHttpOverrides;
  });

  testWidgets('Studio entry boundary uses calm canonical Swedish', (
    tester,
  ) async {
    await _pumpStudio(
      tester,
      authController: TestAuthController(
        entryState: null,
        hasStoredToken: false,
      ),
    );

    expect(
      find.text(
        'Studio är inte tillgängligt för ditt konto just nu. '
        'Gå tillbaka för att fortsätta.',
      ),
      findsOneWidget,
    );
    _expectNoInternalLanguage();
  });

  testWidgets('Studio status failure never renders the raw exception', (
    tester,
  ) async {
    await _pumpStudio(
      tester,
      authController: TestAuthController(profile: testProfile()),
      status: () async => throw StateError('provider transport token failure'),
    );

    expect(
      find.text(
        'Studio kunde inte öppnas. '
        'Gå tillbaka och försök igen om en stund.',
      ),
      findsOneWidget,
    );
    expect(find.textContaining('StateError'), findsNothing);
    _expectNoInternalLanguage();
  });

  testWidgets('pending Studio access explains situation and next outcome', (
    tester,
  ) async {
    await _pumpStudio(
      tester,
      authController: TestAuthController(profile: testProfile()),
      status: () async =>
          const StudioStatus(isTeacher: false, hasApplication: true),
    );

    expect(find.text('Studio är inte tillgängligt ännu'), findsOneWidget);
    expect(
      find.text(
        'Din ansökan behandlas. Du behöver inte göra något just nu. '
        'Studio öppnas när ansökan är klar.',
      ),
      findsOneWidget,
    );
    _expectNoInternalLanguage();
  });

  testWidgets('unavailable Studio access gives one useful next action', (
    tester,
  ) async {
    await _pumpStudio(
      tester,
      authController: TestAuthController(profile: testProfile()),
      status: () async =>
          const StudioStatus(isTeacher: false, hasApplication: false),
    );

    expect(find.text('Studio är inte tillgängligt ännu'), findsOneWidget);
    expect(
      find.text(
        'Studio är till för lärare. Kontakta den som ansvarar för ditt '
        'konto om du behöver tillgång.',
      ),
      findsOneWidget,
    );
    _expectNoInternalLanguage();
  });
}

Future<void> _pumpStudio(
  WidgetTester tester, {
  required TestAuthController authController,
  Future<StudioStatus> Function()? status,
}) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        ...appShellTestOverrides(),
        authControllerProvider.overrideWith((ref) => authController),
        if (status != null)
          studioStatusProvider.overrideWith((ref) => status()),
      ],
      child: const MaterialApp(home: StudioPage()),
    ),
  );
  await settleLayout(tester);
}

void _expectNoInternalLanguage() {
  for (final prohibited in const <String>[
    'Backend',
    'API',
    'Baseline',
    'administrator',
    'provider',
    'transport',
    'token',
  ]) {
    expect(find.textContaining(prohibited), findsNothing);
  }
}
