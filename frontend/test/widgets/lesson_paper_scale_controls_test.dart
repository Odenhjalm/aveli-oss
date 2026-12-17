import 'dart:async';
import 'dart:io';
import 'dart:ui' show Tristate;

import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/data/models/text_bundle.dart';
import 'package:aveli/editor/document/lesson_document.dart';
import 'package:aveli/editor/document/lesson_document_renderer.dart';
import 'package:aveli/features/assessments/application/assessment_providers.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/courses/data/lesson_view_surface.dart';
import 'package:aveli/features/courses/presentation/lesson_page.dart';
import 'package:aveli/shared/theme/light_theme.dart';

import '../features/widget_screenshots/iphone_widget_screenshot_test_helpers.dart'
    show TestImageHttpOverrides, appShellTestOverrides;

const _prefix = 'course_lesson.lesson.paper_scale';
const _decrease = ValueKey('lesson-paper-scale-decrease');
const _increase = ValueKey('lesson-paper-scale-increase');

List<TextBundle> _bundles({String? omit}) => [
  TextBundle(
    bundleId: 'course_lesson.chrome.v1',
    locale: 'sv-SE',
    version: 'fixture',
    hash: 'fixture',
    texts: <String, TextNode>{
      '$_prefix.label': const TextNode(value: 'Textstorlek'),
      '$_prefix.decrease': const TextNode(value: 'Minska textstorlek'),
      '$_prefix.increase': const TextNode(value: 'Öka textstorlek'),
      for (final percent in LessonPaperScaleTexts.percentages)
        '$_prefix.percent_$percent': TextNode(value: '$percent %'),
    }..remove(omit),
  ),
];

void main() {
  late HttpOverrides? previousHttpOverrides;
  setUpAll(() {
    previousHttpOverrides = HttpOverrides.current;
    HttpOverrides.global = TestImageHttpOverrides();
  });
  tearDownAll(() => HttpOverrides.global = previousHttpOverrides);

  test('incomplete or ambiguous catalog copy has no local fallback', () {
    expect(LessonPaperScaleTexts.fromBundles([]), isNull);
    for (final id in [
      '$_prefix.label',
      '$_prefix.decrease',
      '$_prefix.increase',
      for (final percent in LessonPaperScaleTexts.percentages)
        '$_prefix.percent_$percent',
    ]) {
      expect(LessonPaperScaleTexts.fromBundles(_bundles(omit: id)), isNull);
    }
    expect(
      LessonPaperScaleTexts.fromBundles([..._bundles(), ..._bundles()]),
      isNull,
    );
  });

  testWidgets(
    'all percentages are reachable with Swedish labels and bounded actions',
    (tester) async {
      final semantics = tester.ensureSemantics();
      try {
        await tester.pumpWidget(const _ControlsHarness());
        _expectScale(tester, 100);
        final group = tester.getSemantics(
          find.byKey(const ValueKey('lesson-paper-scale-value')),
        );
        expect(group.label, 'Textstorlek');
        expect(group.value, '100 %');
        expect(find.byIcon(Icons.remove), findsOneWidget);
        expect(find.byIcon(Icons.add), findsOneWidget);
        for (final key in [_decrease, _increase]) {
          final size = tester.getSize(find.byKey(key));
          expect(size.width, greaterThanOrEqualTo(48));
          expect(size.height, greaterThanOrEqualTo(48));
        }
        for (final percent in [75, 50, 25]) {
          await tester.tap(find.byKey(_decrease));
          await tester.pump();
          _expectScale(tester, percent);
        }
        final minus = tester.getSemantics(find.byKey(_decrease));
        expect(minus.label, 'Minska textstorlek');
        expect(
          minus.getSemanticsData().flagsCollection.isEnabled,
          Tristate.isFalse,
        );
        expect(
          minus.getSemanticsData().hasAction(SemanticsAction.tap),
          isFalse,
        );
        await tester.tap(find.byKey(_decrease), warnIfMissed: false);
        await tester.pump();
        _expectScale(tester, 25);
        for (final percent in [50, 75, 100, 125, 150, 175, 200]) {
          await tester.tap(find.byKey(_increase));
          await tester.pump();
          _expectScale(tester, percent);
        }
        final plus = tester.getSemantics(find.byKey(_increase));
        expect(plus.label, 'Öka textstorlek');
        expect(
          plus.getSemanticsData().flagsCollection.isEnabled,
          Tristate.isFalse,
        );
        expect(plus.getSemanticsData().hasAction(SemanticsAction.tap), isFalse);
        await tester.tap(find.byKey(_increase), warnIfMissed: false);
        await tester.pump();
        _expectScale(tester, 200);
        expect(tester.takeException(), isNull);
      } finally {
        semantics.dispose();
      }
    },
  );

  testWidgets(
    'Tab, Space and Enter work and focus remains visible at both limits',
    (tester) async {
      final semantics = tester.ensureSemantics();
      try {
        await tester.pumpWidget(const _ControlsHarness());
        await tester.sendKeyEvent(LogicalKeyboardKey.tab);
        await tester.pump();
        final minusFocus = _focusOf(tester, _decrease);
        expect(minusFocus.hasFocus, isTrue);
        for (var step = 0; step < 3; step++) {
          await tester.sendKeyEvent(LogicalKeyboardKey.space);
          await tester.pump();
        }
        _expectScale(tester, 25);
        expect(minusFocus.hasFocus, isTrue);
        _expectFocusBorder(tester, _decrease);
        await tester.sendKeyEvent(LogicalKeyboardKey.enter);
        await tester.pump();
        _expectScale(tester, 25);
        await tester.sendKeyEvent(LogicalKeyboardKey.tab);
        await tester.pump();
        final plusFocus = _focusOf(tester, _increase);
        expect(plusFocus.hasFocus, isTrue);
        for (var step = 0; step < 7; step++) {
          await tester.sendKeyEvent(LogicalKeyboardKey.enter);
          await tester.pump();
        }
        _expectScale(tester, 200);
        expect(plusFocus.hasFocus, isTrue);
        _expectFocusBorder(tester, _increase);
        await tester.sendKeyEvent(LogicalKeyboardKey.space);
        await tester.pump();
        _expectScale(tester, 200);
        expect(plusFocus.hasFocus, isTrue);
      } finally {
        semantics.dispose();
      }
    },
  );

  testWidgets('controls reflow at narrow width with enlarged system text', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(320, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(const _ControlsHarness(textScale: 2));
    for (var step = 0; step < 4; step++) {
      await tester.tap(find.byKey(_increase));
      await tester.pump();
    }
    for (final key in [_decrease, _increase]) {
      final rect = tester.getRect(find.byKey(key));
      expect(rect.left, greaterThanOrEqualTo(0));
      expect(rect.right, lessThanOrEqualTo(320));
    }
    _expectScale(tester, 200);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'LessonPage owns the scale, shares it with exercises, and resets for another lesson',
    (tester) async {
      tester.view.physicalSize = const Size(1440, 1200);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final source = StateProvider<LessonViewSurface>((ref) => _surface());
      Completer<void>? reloadGate;
      final container = await _pumpLessonPage(
        tester,
        source,
        beforeLoad: () async => await reloadGate?.future,
      );
      expect(find.byType(LessonPaperScaleControls), findsNothing);
      await tester.tap(find.text('Papper'));
      await tester.pumpAndSettle();
      _expectScale(tester, 100);
      await tester.tap(find.byKey(_increase));
      await tester.pumpAndSettle();
      _expectScale(tester, 125);
      final previews = tester.widgetList<LessonDocumentPreview>(
        find.byType(LessonDocumentPreview),
      );
      expect(previews.length, 2);
      expect(
        previews.every((preview) => preview.paperScalePercent == 125),
        isTrue,
      );
      await tester.tap(find.text('Glas'));
      await tester.pumpAndSettle();
      expect(find.byType(LessonPaperScaleControls), findsNothing);
      await tester.tap(find.text('Papper'));
      await tester.pumpAndSettle();
      _expectScale(tester, 125);
      reloadGate = Completer<void>();
      container.read(source.notifier).state = _surface();
      await tester.pump();
      expect(find.byType(CircularProgressIndicator), findsOneWidget);
      reloadGate.complete();
      await tester.pumpAndSettle();
      _expectScale(tester, 125);
      reloadGate = null;
      container.read(source.notifier).state = _surface(id: 'lesson-two');
      await tester.pumpAndSettle();
      _expectScale(tester, 100);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'missing catalog copy suppresses only controls and preserves lesson content',
    (tester) async {
      final source = StateProvider<LessonViewSurface>(
        (ref) => _surface(bundles: _bundles(omit: '$_prefix.increase')),
      );
      await _pumpLessonPage(tester, source);
      await tester.tap(find.text('Papper'));
      await tester.pumpAndSettle();
      expect(find.byType(LessonPaperScaleControls), findsNothing);
      expect(find.byType(LessonDocumentPreview), findsWidgets);
      expect(tester.takeException(), isNull);
    },
  );
}

void _expectScale(WidgetTester tester, int percent) {
  final controls = find.byType(LessonPaperScaleControls);
  expect(tester.widget<LessonPaperScaleControls>(controls).percent, percent);
  expect(
    find.descendant(of: controls, matching: find.byType(Text)),
    findsNothing,
  );
  final semantics = tester.widget<Semantics>(
    find.byKey(const ValueKey('lesson-paper-scale-value')),
  );
  expect(semantics.properties.label, 'Textstorlek');
  expect(semantics.properties.value, '$percent %');
  expect(semantics.properties.liveRegion, isTrue);
}

FocusNode _focusOf(WidgetTester tester, Key key) => tester
    .widget<FocusableActionDetector>(
      find.descendant(
        of: find.byKey(key),
        matching: find.byType(FocusableActionDetector),
      ),
    )
    .focusNode!;

void _expectFocusBorder(WidgetTester tester, Key key) {
  final material = tester.widget<Material>(
    find.descendant(of: find.byKey(key), matching: find.byType(Material)),
  );
  final shape = material.shape! as RoundedRectangleBorder;
  expect(shape.side.width, 2);
  expect(shape.side.color, isNot(Colors.transparent));
}

class _ControlsHarness extends StatefulWidget {
  const _ControlsHarness({this.textScale = 1});
  final double textScale;

  @override
  State<_ControlsHarness> createState() => _ControlsHarnessState();
}

class _ControlsHarnessState extends State<_ControlsHarness> {
  int percent = 100;

  @override
  Widget build(BuildContext context) => MaterialApp(
    theme: buildLightTheme(),
    home: Builder(
      builder: (context) => MediaQuery(
        data: MediaQuery.of(
          context,
        ).copyWith(textScaler: TextScaler.linear(widget.textScale)),
        child: Scaffold(
          body: Padding(
            padding: const EdgeInsets.all(32),
            child: LessonPaperScaleControls(
              percent: percent,
              texts: LessonPaperScaleTexts.fromBundles(_bundles())!,
              onChanged: (value) => setState(() => percent = value),
            ),
          ),
        ),
      ),
    ),
  );
}

Future<ProviderContainer> _pumpLessonPage(
  WidgetTester tester,
  StateProvider<LessonViewSurface> source, {
  Future<void> Function()? beforeLoad,
}) async {
  final container = ProviderContainer(
    overrides: [
      ...appShellTestOverrides(),
      lessonDetailProvider.overrideWith((ref, id) async {
        final surface = ref.watch(source);
        await beforeLoad?.call();
        return surface;
      }),
      courseEntryViewProvider.overrideWith(
        (ref, id) async => throw StateError('No timeline fixture'),
      ),
      courseAssessmentsProvider.overrideWith(
        (ref, id) async => throw StateError('No assessment fixture'),
      ),
    ],
  );
  addTearDown(container.dispose);
  await tester.pumpWidget(
    UncontrolledProviderScope(
      container: container,
      child: MaterialApp(
        theme: buildLightTheme(),
        home: const LessonPage(lessonId: 'lesson-one'),
      ),
    ),
  );
  await tester.pumpAndSettle();
  return container;
}

LessonViewSurface _surface({
  String id = 'lesson-one',
  List<TextBundle>? bundles,
}) => LessonViewSurface(
  lesson: LessonViewLesson(
    id: id,
    courseId: 'course-paper',
    lessonTitle: 'Läs i egen takt',
    position: 1,
    contentDocument: const LessonDocument(
      blocks: [
        LessonParagraphBlock(
          children: [LessonTextRun('ÅÄÖ åäö och j g p q y.')],
        ),
      ],
    ),
  ),
  navigation: const LessonViewNavigation(
    previousLessonId: null,
    nextLessonId: null,
  ),
  access: const LessonViewAccess(
    hasAccess: true,
    isEnrolled: true,
    isInDrip: false,
    isPremium: false,
    canEnroll: false,
    canPurchase: false,
  ),
  progression: const LessonViewProgression(unlocked: true, reason: 'available'),
  media: const [],
  textBundles: bundles ?? _bundles(),
  exercises: [
    LessonViewExercise(
      exerciseId: 'exercise-one',
      lessonId: id,
      exerciseTitle: 'Reflektion',
      position: 1,
      progression: const LessonViewExerciseProgression(
        unlocked: true,
        reason: 'available',
      ),
      media: const [],
      contentDocument: const LessonDocument(
        blocks: [
          LessonParagraphBlock(
            children: [LessonTextRun('Övning med ÅÄÖ åäö.')],
          ),
        ],
      ),
    ),
  ],
);
