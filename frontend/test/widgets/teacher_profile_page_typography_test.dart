import 'dart:io';
import 'dart:ui' show SemanticsAction, Tristate;

import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/features/community/presentation/teacher_profile_page.dart';
import 'package:aveli/features/community/application/profile_window_providers.dart';
import 'package:aveli/features/community/data/profile_window_api.dart';
import 'package:aveli/features/community/data/profile_window_model.dart';
import 'package:aveli/features/teacher_identity/application/teacher_identity_providers.dart';
import 'package:aveli/features/teacher_identity/data/teacher_identity_repository.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/theme/design_tokens.dart';
import 'package:aveli/shared/theme/light_theme.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import '../features/community/profile_window_test_fixtures.dart';
import '../features/widget_screenshots/iphone_widget_screenshot_test_helpers.dart';

const _renderInputs = AppRenderInputs(
  brand: BrandRenderInputs(
    logo: BrandLogoRenderInput(resolvedUrl: 'https://assets.test/logo.png'),
  ),
  ui: UiRenderInputs(
    backgrounds: UiBackgroundRenderInputs(
      defaultBackground: UiBackgroundRenderInput(
        resolvedUrl: 'https://assets.test/background.png',
      ),
      lesson: UiBackgroundRenderInput(
        resolvedUrl: 'https://assets.test/lesson-background.png',
      ),
      observatory: UiBackgroundRenderInput(
        resolvedUrl: 'https://assets.test/observatory-background.png',
      ),
    ),
  ),
);

const _profile = TeacherIdentityPublicProfile(
  teacher: TeacherIdentityTeacher(
    teacherId: 'teacher-1',
    displayName: 'Tyra Kontrast',
    profileImageUrl: null,
    shortBio: 'Readable teacher biography for long-form trust.',
    profilePath: '/teacher/profile/teacher-1',
  ),
  blocks: [
    TeacherIdentityBlock(
      type: 'text',
      title: 'Min väg som lärare',
      body: 'Long-form story text that needs strong contrast on glass.',
      caption: 'Bildtext som också ska vara läsbar.',
      media: null,
    ),
    TeacherIdentityBlock(
      type: 'pdf',
      title: 'Certifikat',
      body: null,
      caption: null,
      media: TeacherIdentityMedia(
        mediaType: 'pdf',
        resolvedUrl: 'https://assets.test/certificate.pdf',
      ),
    ),
  ],
  courses: [
    TeacherIdentityCourse(
      slug: 'kontrastkurs',
      title: 'Kontrastkurs',
      description: 'Course card body copy should use the dark body token.',
      coverUrl: null,
    ),
  ],
  specialOffers: [
    TeacherIdentitySpecialOffer(
      id: 'offer-1',
      productTitle: 'Specialpaket',
      productTagline: 'Offer card body copy should use the dark body token.',
      packageDescription: 'Fallback offer package description.',
      formattedPrice: null,
      imageUrl: null,
    ),
  ],
);

List<TextStyle?> _stylesForText(WidgetTester tester, String text) {
  return tester
      .widgetList<Text>(find.text(text))
      .map((widget) => widget.style)
      .toList(growable: false);
}

void _expectStyleColor(
  WidgetTester tester,
  String text,
  Color color, {
  FontWeight? fontWeight,
}) {
  final styles = _stylesForText(tester, text);
  expect(styles, isNotEmpty, reason: 'Expected "$text" to render.');
  expect(
    styles,
    contains(
      predicate<TextStyle?>((style) {
        return style?.color == color &&
            (fontWeight == null || style?.fontWeight == fontWeight);
      }, 'has color $color${fontWeight == null ? '' : ' and $fontWeight'}'),
    ),
  );
}

Future<List<UiBackgroundRenderInputKey>> _pumpTeacherProfile(
  WidgetTester tester, {
  AppConfig appConfig = const AppConfig(
    apiBaseUrl: 'https://api.test',
    subscriptionsEnabled: false,
  ),
  TeacherIdentityPublicProfile profile = _profile,
  List<Override> extraOverrides = const <Override>[],
}) async {
  final backgroundKeys = <UiBackgroundRenderInputKey>[];
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        appConfigProvider.overrideWithValue(appConfig),
        appRenderInputsProvider.overrideWith((ref) async => _renderInputs),
        brandLogoRenderInputProvider.overrideWith(
          (ref) async => _renderInputs.brand.logo,
        ),
        uiBackgroundRenderInputProvider.overrideWith((ref, key) async {
          backgroundKeys.add(key);
          return switch (key) {
            UiBackgroundRenderInputKey.defaultBackground =>
              _renderInputs.ui.backgrounds.defaultBackground,
            UiBackgroundRenderInputKey.lesson =>
              _renderInputs.ui.backgrounds.lesson,
            UiBackgroundRenderInputKey.observatory =>
              _renderInputs.ui.backgrounds.observatory,
          };
        }),
        teacherIdentityProvider.overrideWith((ref, teacherId) async => profile),
        ...extraOverrides,
      ],
      child: MaterialApp(
        theme: buildLightTheme(),
        home: const TeacherProfilePage(userId: 'teacher-1'),
      ),
    ),
  );
  await tester.pumpAndSettle();
  return backgroundKeys;
}

void main() {
  late HttpOverrides? previousHttpOverrides;

  setUpAll(() {
    previousHttpOverrides = HttpOverrides.current;
    HttpOverrides.global = TestImageHttpOverrides();
  });

  tearDownAll(() {
    HttpOverrides.global = previousHttpOverrides;
  });

  testWidgets('dark window: the teacher avatar is a picture, not a command (DCSA01 §8)', (
    tester,
  ) async {
    await tester.binding.setSurfaceSize(const Size(1200, 1400));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await _pumpTeacherProfile(
      tester,
      extraOverrides: [
        profileWindowAvailableProvider.overrideWithValue(false),
      ],
    );

    expect(
      find.byKey(const ValueKey<String>('profile-window-trigger-teacher-1')),
      findsNothing,
    );
    expect(find.text('Tyra Kontrast'), findsWidgets);
  });

  testWidgets(
    'uses lesson background while preserving Teacher Identity rendering',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(1200, 1400));
      addTearDown(() => tester.binding.setSurfaceSize(null));
      final backgroundKeys = await _pumpTeacherProfile(
        tester,
        extraOverrides: [
          profileWindowAvailableProvider.overrideWithValue(true),
        ],
      );
      final data = tester.getSemantics(
        find.byKey(const ValueKey<String>('profile-window-trigger-teacher-1')),
      ).getSemanticsData();
      expect(data.label, 'Tyra Kontrast');
      expect(data.flagsCollection.isButton, isTrue);
      expect(data.flagsCollection.isFocused, isNot(Tristate.none));
      expect(data.hasAction(SemanticsAction.tap), isTrue);

      expect(backgroundKeys.last, UiBackgroundRenderInputKey.lesson);
      _expectStyleColor(
        tester,
        'Tyra Kontrast',
        Colors.white,
        fontWeight: FontWeight.w900,
      );
      _expectStyleColor(tester, 'Min väg som lärare', Colors.white);
      _expectStyleColor(tester, 'Certifikat', Colors.white);
      _expectStyleColor(tester, 'Kurser', Colors.white);
      _expectStyleColor(tester, 'Specialerbjudanden', Colors.white);
      _expectStyleColor(tester, 'Kontrastkurs', Colors.white);
      _expectStyleColor(tester, 'Specialpaket', Colors.white);

      _expectStyleColor(
        tester,
        'Readable teacher biography for long-form trust.',
        DesignTokens.bodyTextColor,
      );
      _expectStyleColor(
        tester,
        'Long-form story text that needs strong contrast on glass.',
        DesignTokens.bodyTextColor,
      );
      _expectStyleColor(
        tester,
        'Bildtext som också ska vara läsbar.',
        DesignTokens.bodyTextColor,
      );
      _expectStyleColor(
        tester,
        'Course card body copy should use the dark body token.',
        DesignTokens.bodyTextColor,
      );
      _expectStyleColor(
        tester,
        'Offer card body copy should use the dark body token.',
        DesignTokens.bodyTextColor,
      );
      expect(find.text('Öppna PDF'), findsOneWidget);
    },
  );

  testWidgets(
    'free learner iOS hides teacher profile Special Offer acquisition cards',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(1200, 1400));
      addTearDown(() => tester.binding.setSurfaceSize(null));
      final profile = TeacherIdentityPublicProfile(
        teacher: _profile.teacher,
        blocks: _profile.blocks,
        courses: _profile.courses,
        specialOffers: const [
          TeacherIdentitySpecialOffer(
            id: 'offer-1',
            productTitle: 'Specialpaket',
            productTagline: 'Offer card body copy should not render.',
            packageDescription: 'Fallback offer package description.',
            formattedPrice: '2500 kr',
            imageUrl: null,
          ),
        ],
      );

      await _pumpTeacherProfile(
        tester,
        appConfig: const AppConfig(
          apiBaseUrl: 'https://api.test',
          subscriptionsEnabled: false,
          releasePosture: 'free_learner',
          iosRuntime: true,
        ),
        profile: profile,
      );

      expect(find.text('Tyra Kontrast'), findsWidgets);
      expect(find.text('Kurser'), findsOneWidget);
      expect(find.text('Kontrastkurs'), findsOneWidget);
      expect(find.text('Specialerbjudanden'), findsNothing);
      expect(find.text('Specialpaket'), findsNothing);
      expect(find.text('2500 kr'), findsNothing);
      expect(find.text('Visa erbjudande'), findsNothing);
      expect(find.textContaining('Offer card body copy'), findsNothing);
    },
  );

  testWidgets('keeps Teacher Identity readable on compact mobile width', (
    tester,
  ) async {
    await tester.binding.setSurfaceSize(const Size(390, 844));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final backgroundKeys = await _pumpTeacherProfile(tester);

    expect(backgroundKeys.last, UiBackgroundRenderInputKey.lesson);
    expect(find.byType(ListView), findsOneWidget);
    expect(find.text('Tyra Kontrast'), findsWidgets);
    expect(
      find.text('Long-form story text that needs strong contrast on glass.'),
      findsOneWidget,
    );
    expect(find.text('Öppna PDF'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('a tap on the teacher avatar opens the profile window (T-E07)', (
    tester,
  ) async {
    final api = _FakeProfileWindowApi();
    await _pumpTeacherProfile(
      tester,
      extraOverrides: [
        ...windowReadOverrides(),
        profileWindowApiProvider.overrideWithValue(api),
        profileWindowAvailableProvider.overrideWithValue(true),
      ],
    );
    await tester.tap(
      find.byKey(const ValueKey<String>('profile-window-trigger-teacher-1')),
    );
    await tester.pumpAndSettle();
    expect(api.fetched, <String>['teacher-1']);
    expect(
      find.byKey(const ValueKey<String>('profile-window')),
      findsOneWidget,
    );
    expect(find.text('Anna Andersson'), findsOneWidget);
    expect(find.text('Jag arbetar med healing sedan 2019.'), findsOneWidget);
  });
}

class _FakeProfileWindowApi implements ProfileWindowApi {
  _FakeProfileWindowApi();

  final List<String> fetched = <String>[];

  @override
  Future<ProfileWindow> fetch(String userId) async {
    fetched.add(userId);
    return ProfileWindow.fromResponse(<String, Object?>{
      'user_id': userId,
      'state': 'active',
      'display_name': 'Anna Andersson',
      'photo_url': null,
      'bio': 'Jag arbetar med healing sedan 2019.',
      'teacher': null,
      'sections': <String>['identity'],
      'self_view': false,
      'text_bundles': <Object?>[
        <String, Object?>{
          'bundle_id': 'profile_window.v1',
          'locale': 'sv-SE',
          'version': '1',
          'hash': 'abc',
          'texts': <String, String>{'profile_window.close': 'Stäng'},
        },
      ],
    });
  }
}
