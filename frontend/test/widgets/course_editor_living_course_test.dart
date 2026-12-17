import 'dart:async';
import 'dart:io';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/editor/document/lesson_document.dart';
import 'package:aveli/features/assessments/data/assessment_presentation.dart';
import 'package:aveli/features/studio/application/studio_providers.dart';
import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/features/studio/data/studio_repository.dart';
import 'package:aveli/features/studio/presentation/course_editor_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import '../features/widget_screenshots/iphone_widget_screenshot_test_helpers.dart';

void main() {
  late HttpOverrides? originalHttp;
  setUpAll(() {
    originalHttp = HttpOverrides.current;
    HttpOverrides.global = TestImageHttpOverrides();
  });
  tearDownAll(() => HttpOverrides.global = originalHttp);

  test('drip authoring keeps completed backend text and rejects templates', () {
    final payload = <String, Object?>{
      'mode': 'custom_lesson_offsets',
      'schedule_locked': true,
      'lock_reason': 'first_enrollment_exists',
      'legacy_uniform': null,
      'custom_schedule': {
        'rows': [
          {'lesson_id': 'remaining', 'unlock_offset_days': 7},
        ],
      },
      'presentation': {
        'first_remaining_lesson': 'Backendens färdiga lektionsbesked.',
      },
    };
    expect(
      DripAuthoring.fromResponse(
        payload,
      ).presentation.text('first_remaining_lesson'),
      'Backendens färdiga lektionsbesked.',
    );
    payload['presentation'] = {
      'first_remaining_lesson':
          'Första kvarvarande lektionen låses upp dag {dag}.',
    };
    expect(() => DripAuthoring.fromResponse(payload), throwsStateError);
    payload.remove('presentation');
    expect(
      DripAuthoring.fromResponse(
        payload,
      ).presentation.optional('first_remaining_lesson'),
      isNull,
    );
  });

  testWidgets(
    'L3 append refreshes locked schedule without replacing course or lesson drafts',
    (tester) async {
      final repository = _LivingCourseRepository();
      await _pumpEditor(tester, repository);
      final courseTitle = tester.widget<TextField>(_field('Titel')).controller!;
      final description = tester
          .widget<TextField>(_field('Beskrivning'))
          .controller!;
      courseTitle.text = 'Osparad kurstitel';
      description.text = 'Osparad kursbeskrivning';
      await _append(tester, repository);

      final lessonTitle = tester
          .widget<TextField>(_field('Lektionstitel'))
          .controller!;
      final body = tester.widget<TextField>(_body());
      final bodyController = body.controller!;
      final bodyFocus = body.focusNode;
      final contentReads = repository.contentReads;
      await tester.enterText(_field('Lektionstitel'), 'Osparat lektionsnamn');
      await tester.enterText(_body(), 'Osparad lektionsredigering');
      final bodyValue = bodyController.value;
      repository.releaseMetadata();
      await _until(
        tester,
        () => _mode('custom_lesson_offsets').evaluate().isNotEmpty,
      );

      expect(
        tester.widget<TextField>(_field('Titel')).controller,
        same(courseTitle),
      );
      expect(courseTitle.text, 'Osparad kurstitel');
      expect(description.text, 'Osparad kursbeskrivning');
      expect(
        tester.widget<TextField>(_field('Lektionstitel')).controller,
        same(lessonTitle),
      );
      expect(lessonTitle.text, 'Osparat lektionsnamn');
      expect(
        tester.widget<TextField>(_body()).controller,
        same(bodyController),
      );
      expect(tester.widget<TextField>(_body()).focusNode, same(bodyFocus));
      expect(bodyController.value, bodyValue);
      expect(repository.contentReads, contentReads);
      expect(repository.publicContentReads, 1);
      expect(find.textContaining('valfri fördjupning'), findsNothing);
      final schedule = tester
          .widget<DropdownButtonFormField<DripAuthoringMode>>(
            _mode('custom_lesson_offsets'),
          );
      expect(schedule.onChanged, isNull);
    },
  );

  testWidgets(
    'existing locked custom course can append through the ordinary button',
    (tester) async {
      final repository = _LivingCourseRepository(
        initialMode: DripAuthoringMode.customLessonOffsets,
      );
      await _pumpEditor(tester, repository);
      await _append(tester, repository);
      expect(repository.created, isTrue);
      repository.releaseMetadata();
      await _until(
        tester,
        () => find.text('Lektion skapad.').evaluate().isNotEmpty,
      );
      expect(repository.lastCreatedPosition, 3);
      expect(find.textContaining('valfri fördjupning'), findsNothing);
    },
  );

  testWidgets(
    'no-drip append reports schedule access without declaring optional completion',
    (tester) async {
      final repository = _LivingCourseRepository(
        initialMode: DripAuthoringMode.noDripImmediateAccess,
      );
      await _pumpEditor(tester, repository);
      await _append(tester, repository);
      repository.releaseMetadata();
      await _until(
        tester,
        () => find
            .text(
              'Lektion skapad. Deltagarna får åtkomst enligt kursens schema.',
            )
            .evaluate()
            .isNotEmpty,
      );
      expect(_mode('no_drip_immediate_access'), findsOneWidget);
      expect(find.textContaining('valfri fördjupning'), findsNothing);
    },
  );

  testWidgets(
    'LC append renders changed backend copy and never invents a missing value',
    (tester) async {
      for (final message in <String?>[
        'Backendens sparade lektionsbesked.',
        null,
      ]) {
        final repository = _LivingCourseRepository(
          initialMode: DripAuthoringMode.noDripImmediateAccess,
          appendMessage: message,
        );
        await _pumpEditor(tester, repository);
        await _append(tester, repository);
        repository.releaseMetadata();
        await tester.pumpAndSettle();
        if (message != null) expect(find.text(message), findsOneWidget);
        expect(
          find.text(
            'Lektion skapad. Deltagarna får åtkomst enligt kursens schema.',
          ),
          findsNothing,
        );
        expect(find.text('Lektion skapad.'), findsNothing);
        await tester.pumpWidget(const SizedBox.shrink());
        await tester.pumpAndSettle();
      }
    },
  );

  testWidgets(
    'remaining lesson copy is rendered without local date interpolation',
    (tester) async {
      final repository = _LivingCourseRepository(
        remainingMessage: 'Backendens besked om kvarvarande lektion.',
      );
      await _pumpEditor(tester, repository);
      final remove = find.byTooltip('Ta bort från kursen').first;
      await tester.ensureVisible(remove);
      await tester.tap(remove);
      await tester.pumpAndSettle();
      await tester.tap(
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.text('Ta bort från kursen'),
        ),
      );
      await _until(tester, () => repository.metadataRefreshRequested);
      repository.releaseMetadata();
      await _until(
        tester,
        () => find
            .text('Backendens besked om kvarvarande lektion.')
            .evaluate()
            .isNotEmpty,
      );
      expect(
        find.text('Första kvarvarande lektionen låses upp dag 7.'),
        findsNothing,
      );
    },
  );

  testWidgets(
    'unlocked schedule draft survives the post-append metadata read',
    (tester) async {
      final repository = _LivingCourseRepository(locked: false);
      await _pumpEditor(tester, repository);
      final field = find.byKey(
        const ValueKey<String>('course-legacy-interval-field'),
      );
      final interval = tester.widget<TextField>(field).controller!;
      interval.text = '19';
      await _append(tester, repository);
      repository.releaseMetadata();
      await _until(
        tester,
        () => find.text('Lektion skapad.').evaluate().isNotEmpty,
      );
      expect(tester.widget<TextField>(field).controller, same(interval));
      expect(interval.text, '19');
      expect(_mode('legacy_uniform_drip'), findsOneWidget);
    },
  );

  testWidgets('successful reorder reloads only canonical schedule metadata', (
    tester,
  ) async {
    final repository = _LivingCourseRepository();
    await _pumpEditor(tester, repository);
    final title = tester.widget<TextField>(_field('Titel')).controller!;
    title.text = 'Behåll min kurstitel';
    final list = tester.widget<ReorderableListView>(
      find.byType(ReorderableListView).first,
    );
    list.onReorder(0, 1);
    await _until(tester, () => repository.metadataRefreshRequested);
    expect(repository.reordered, isTrue);
    repository.releaseMetadata();
    await _until(
      tester,
      () => _mode('custom_lesson_offsets').evaluate().isNotEmpty,
    );
    expect(title.text, 'Behåll min kurstitel');
    expect(repository.publicContentReads, 1);
  });

  testWidgets(
    'retirement reloads the converted schedule and keeps course draft',
    (tester) async {
      final repository = _LivingCourseRepository();
      await _pumpEditor(tester, repository);
      final title = tester.widget<TextField>(_field('Titel')).controller!;
      title.text = 'Behåll kursutkastet';
      final remove = find.byTooltip('Ta bort från kursen').first;
      await tester.ensureVisible(remove);
      await tester.tap(remove);
      await tester.pumpAndSettle();
      await tester.tap(
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.text('Ta bort från kursen'),
        ),
      );
      await _until(tester, () => repository.metadataRefreshRequested);
      expect(repository.retired, isTrue);
      repository.releaseMetadata();
      await _until(
        tester,
        () => _mode('custom_lesson_offsets').evaluate().isNotEmpty,
      );
      expect(title.text, 'Behåll kursutkastet');
      expect(find.text('Lektion borttagen från kursen.'), findsOneWidget);
      expect(
        find.text('Första kvarvarande lektionen låses upp dag 7.'),
        findsOneWidget,
      );
      expect(find.text('Första lektionen måste starta dag 0.'), findsNothing);
      expect(find.text('Första lektionen startar direkt.'), findsNothing);
    },
  );

  testWidgets(
    'late metadata after changing course cannot replace the new course schedule',
    (tester) async {
      final repository = _LivingCourseRepository();
      await _pumpEditor(tester, repository);
      await _append(tester, repository);
      final dropdown = tester.widget<DropdownButtonFormField<String>>(
        find.byKey(const ValueKey('course-course-1')),
      );
      dropdown.onChanged!('course-2');
      await _until(
        tester,
        () => _mode('no_drip_immediate_access').evaluate().isNotEmpty,
      );
      repository.releaseMetadata();
      await tester.pump(const Duration(milliseconds: 100));
      expect(
        tester.widget<TextField>(_field('Titel')).controller!.text,
        'Annan kurs',
      );
      expect(_mode('no_drip_immediate_access'), findsOneWidget);
      expect(_mode('custom_lesson_offsets'), findsNothing);
    },
  );

  testWidgets(
    'metadata failure reports the saved mutation without claiming create failed',
    (tester) async {
      final repository = _LivingCourseRepository();
      await _pumpEditor(tester, repository);
      await _append(tester, repository);
      repository.metadata.completeError(StateError('Metadata unavailable'));
      await _until(
        tester,
        () => find
            .textContaining(
              'Ändringen sparades, men kursschemat kunde inte läsas om',
            )
            .evaluate()
            .isNotEmpty,
      );
      expect(repository.created, isTrue);
      expect(find.textContaining('Kunde inte skapa lektion'), findsNothing);
    },
  );
}

Finder _field(String label) => find.byWidgetPredicate(
  (widget) => widget is TextField && widget.decoration?.labelText == label,
);
Finder _body() =>
    find.byKey(const ValueKey<String>('lesson_document_editor_node_0'));
Finder _mode(String mode) =>
    find.byKey(ValueKey<String>('course-drip-mode-$mode'));

Future<void> _until(WidgetTester tester, bool Function() done) async {
  for (var i = 0; i < 100; i++) {
    await tester.pump(const Duration(milliseconds: 20));
    if (done()) return;
  }
  fail('Editor did not reach the expected state');
}

Future<void> _pumpEditor(
  WidgetTester tester,
  _LivingCourseRepository repository,
) async {
  tester.view.physicalSize = const Size(1440, 1000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        ...appShellTestOverrides(),
        authControllerProvider.overrideWith(
          (ref) => TestAuthController(profile: testProfile()),
        ),
        studioRepositoryProvider.overrideWithValue(repository),
        studioStatusProvider.overrideWith(
          (ref) async =>
              const StudioStatus(isTeacher: true, hasApplication: false),
        ),
        teacherSpecialOfferExecutionProvider.overrideWith((ref) async => null),
      ],
      child: MaterialApp(
        home: CourseEditorScreen(
          courseId: 'course-1',
          studioRepository: repository,
        ),
      ),
    ),
  );
  await _until(tester, () => _body().evaluate().isNotEmpty);
}

Future<void> _append(
  WidgetTester tester,
  _LivingCourseRepository repository,
) async {
  final button = find.widgetWithText(OutlinedButton, 'Lägg till lektion').first;
  await tester.ensureVisible(button);
  await tester.tap(button);
  await _until(
    tester,
    () => repository.metadataRefreshRequested && _body().evaluate().isNotEmpty,
  );
}

class _LivingCourseRepository extends StudioRepository {
  _LivingCourseRepository({
    this.locked = true,
    this.initialMode = DripAuthoringMode.legacyUniformDrip,
    this.appendMessage =
        'Lektion skapad. Deltagarna får åtkomst enligt kursens schema.',
    this.remainingMessage = 'Första kvarvarande lektionen låses upp dag 7.',
  }) : super(
         client: ApiClient(
           baseUrl: 'https://api.test',
           tokenStorage: _TokenStorage(),
         ),
       );

  final bool locked;
  final DripAuthoringMode initialMode;
  final String? appendMessage;
  final String? remainingMessage;
  final metadata = Completer<CourseStudio>();
  bool created = false;
  bool reordered = false;
  bool retired = false;
  bool metadataRefreshRequested = false;
  int contentReads = 0;
  int publicContentReads = 0;
  int? lastCreatedPosition;
  List<LessonStudio> lessons = const [
    LessonStudio(
      id: 'lesson-1',
      courseId: 'course-1',
      lessonTitle: 'Första',
      position: 1,
    ),
    LessonStudio(
      id: 'lesson-2',
      courseId: 'course-1',
      lessonTitle: 'Andra',
      position: 2,
    ),
  ];

  CourseStudio course({bool afterMutation = false}) {
    final mode =
        locked &&
            afterMutation &&
            initialMode == DripAuthoringMode.legacyUniformDrip
        ? DripAuthoringMode.customLessonOffsets
        : initialMode;
    final DripAuthoring authoring = switch (mode) {
      DripAuthoringMode.legacyUniformDrip => DripAuthoring.legacyUniform(
        dripIntervalDays: 7,
        scheduleLocked: locked,
        presentation: _presentation(),
      ),
      DripAuthoringMode.noDripImmediateAccess => DripAuthoring.immediateAccess(
        scheduleLocked: locked,
        presentation: _presentation(),
      ),
      DripAuthoringMode.customLessonOffsets => DripAuthoring.custom(
        scheduleLocked: locked,
        presentation: _presentation(),
        rows: [
          for (final lesson in lessons)
            CustomScheduleRow(
              lessonId: lesson.id,
              unlockOffsetDays: lesson.id == 'lesson-1' ? 0 : 7,
            ),
        ],
      ),
    };
    return CourseStudio(
      id: 'course-1',
      title: 'Levande kurs',
      slug: 'levande-kurs',
      courseGroupId: 'family-1',
      groupPosition: 0,
      coverMediaId: null,
      cover: null,
      priceAmountCents: 10000,
      requiredEnrollmentSource: 'purchase',
      dripAuthoring: authoring,
    );
  }

  SurfacePresentation _presentation() => SurfacePresentation.fromResponse({
    if (appendMessage != null) 'lesson_created_with_schedule': appendMessage!,
    if (retired && remainingMessage != null)
      'first_remaining_lesson': remainingMessage!,
  });

  void releaseMetadata() => metadata.complete(course(afterMutation: true));

  @override
  Future<StudioStatus> fetchStatus() async =>
      const StudioStatus(isTeacher: true, hasApplication: false);
  @override
  Future<List<CourseStudio>> myCourses() async => [course(), _otherCourse];
  @override
  Future<List<CourseFamilyStudio>> myCourseFamilies() async => [
    CourseFamilyStudio(
      id: 'family-1',
      name: 'Testfamilj',
      teacherId: 'teacher-1',
      createdAt: DateTime.utc(2026),
      courseCount: 2,
    ),
  ];
  @override
  Future<CourseStudio> fetchCourseMeta(String courseId) async {
    if (courseId == 'course-2') return _otherCourse;
    if (created || reordered || retired) {
      metadataRefreshRequested = true;
      return metadata.future;
    }
    return course();
  }

  @override
  Future<StudioCoursePublicContent> fetchCoursePublicContent(
    String courseId,
  ) async {
    publicContentReads++;
    return StudioCoursePublicContent(
      courseId: courseId,
      description: 'Sparad beskrivning',
    );
  }

  @override
  Future<List<LessonStudio>> listCourseLessons(String courseId) async =>
      courseId == 'course-2' ? [] : lessons;
  @override
  Future<LessonStudio> createLessonStructure({
    required String courseId,
    required String lessonTitle,
    int position = 0,
    String? specialOfferDependencyConfirmationHash,
  }) async {
    created = true;
    lastCreatedPosition = position;
    final lesson = LessonStudio(
      id: 'lesson-new',
      courseId: courseId,
      lessonTitle: lessonTitle,
      position: position,
    );
    lessons = [...lessons, lesson];
    return lesson;
  }

  @override
  Future<void> reorderCourseLessons(
    String courseId,
    List<Map<String, Object?>> orderedLessons, {
    String? specialOfferDependencyConfirmationHash,
  }) async {
    reordered = true;
  }

  @override
  Future<void> retireLesson(
    String lessonId, {
    required String reason,
    String? specialOfferDependencyConfirmationHash,
  }) async {
    retired = true;
    lessons = lessons.where((lesson) => lesson.id != lessonId).toList();
  }

  @override
  Future<List<StudioLessonExercise>> listLessonExercises(
    String lessonId,
  ) async => [];
  @override
  Future<List<StudioLessonMediaItem>> listLessonMedia(String lessonId) async =>
      [];
  @override
  Future<StudioLessonContentRead> readLessonContent(String id) async {
    contentReads++;
    return StudioLessonContentRead(
      lessonId: id,
      contentDocument: LessonDocument.empty(),
      media: [],
      etag: 'etag-$contentReads',
    );
  }
}

const _otherCourse = CourseStudio(
  id: 'course-2',
  title: 'Annan kurs',
  slug: 'annan-kurs',
  courseGroupId: 'family-1',
  groupPosition: 1,
  coverMediaId: null,
  cover: null,
  priceAmountCents: 10000,
  requiredEnrollmentSource: 'purchase',
);

class _TokenStorage implements TokenStorage {
  @override
  Future<void> clear({int? expectedSessionRevision}) async {}
  @override
  Future<String?> readAccessToken() async => 'token';
  @override
  Future<String?> readRefreshToken() async => 'refresh-token';
  @override
  Future<void> saveTokens({
    required String accessToken,
    required String refreshToken,
    bool Function()? shouldAcceptSession,
    int? expectedSessionRevision,
  }) async {}
  @override
  Future<void> updateAccessToken(String accessToken) async {}
}
