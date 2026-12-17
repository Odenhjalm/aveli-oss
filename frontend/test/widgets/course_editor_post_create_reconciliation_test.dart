import 'dart:async';
import 'dart:io';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/editor/document/lesson_document.dart';
import 'package:aveli/features/studio/application/studio_providers.dart';
import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/features/studio/data/studio_repository.dart';
import 'package:aveli/features/studio/presentation/course_editor_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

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

  testWidgets(
    'exercise append selects, saves and reloads the returned exercise',
    (tester) async {
      final repository = _ExerciseAppendStudioRepository();
      await _pumpCourseEditor(tester, repository);
      await _createLessonAndWaitForReady(tester, repository);
      await _waitForPostCreateReconciliation(tester, repository);
      final app = tester.widget<ProviderScope>(
        find.byType(ProviderScope).first,
      );
      final titleField = find.byWidgetPredicate(
        (widget) =>
            widget is TextField &&
            widget.decoration?.labelText == 'Övningstitel',
      );
      final add = find.byTooltip('Lägg till övning');
      await tester.ensureVisible(add);
      await tester.tap(add);
      await _pumpUntil(
        tester,
        () =>
            titleField.evaluate().isNotEmpty &&
            _lessonBodyField().evaluate().isNotEmpty,
        reason: 'exercise editor did not open',
      );
      expect(
        tester.widget<TextField>(titleField).controller!.text,
        'Ny övning',
      );
      expect(repository.exerciseReads, ['exercise-created']);

      final sibling = find.text('Tidigare övning');
      final created = find.byKey(
        const ValueKey<String>('exercise:lesson-created:exercise-created'),
      );
      expect(sibling, findsOneWidget);
      expect(
        tester.getCenter(sibling).dy,
        lessThan(tester.getCenter(created).dy),
      );

      await tester.enterText(titleField, 'Sparad övning');
      await tester.enterText(_lessonBodyField(), 'Sparat övningsinnehåll');
      final save = find.text('Spara övningsinnehåll');
      await tester.ensureVisible(save);
      await tester.pump();
      await tester.tap(save);
      final savedRowTitle = find.descendant(
        of: created,
        matching: find.text('Sparad övning'),
      );
      await _pumpUntil(
        tester,
        () => savedRowTitle.evaluate().isNotEmpty,
        reason: 'exercise save did not complete',
      );

      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pumpWidget(app);
      await _pumpUntil(
        tester,
        () => _lessonTitleField().evaluate().isNotEmpty,
        reason: 'lesson did not reload',
      );
      final expand = find.byTooltip('Expandera lektion');
      if (expand.evaluate().isNotEmpty) {
        await tester.ensureVisible(expand);
        await tester.tap(expand);
        await tester.pump();
      }
      await tester.ensureVisible(created);
      await tester.tap(savedRowTitle);
      await _pumpUntil(
        tester,
        () =>
            titleField.evaluate().isNotEmpty &&
            _lessonBodyField().evaluate().isNotEmpty,
        reason: 'saved exercise did not reopen',
      );
      expect(repository.exerciseReads, [
        'exercise-created',
        'exercise-created',
      ]);
      expect(
        tester.widget<TextField>(titleField).controller!.text,
        'Sparad övning',
      );
      expect(
        tester.widget<TextField>(_lessonBodyField()).controller!.text,
        'Sparat övningsinnehåll',
      );
      expect(
        tester.getCenter(sibling).dy,
        lessThan(tester.getCenter(created).dy),
      );
    },
  );

  testWidgets(
    'delayed post-create structure response preserves dirty title interaction',
    (tester) async {
      final repository = _DelayedPostCreateStudioRepository();
      await _pumpCourseEditor(tester, repository);

      final session = await _createLessonAndWaitForReady(tester, repository);
      const localValue = TextEditingValue(
        text: 'Lokalt lektionsnamn',
        selection: TextSelection(baseOffset: 2, extentOffset: 12),
        composing: TextRange(start: 0, end: 6),
      );
      await tester.tap(_lessonTitleField());

      final titleFieldBefore = tester.widget<TextField>(_lessonTitleField());
      final titleControllerBefore = titleFieldBefore.controller!;
      titleControllerBefore.value = localValue;
      final titleValueBefore = titleControllerBefore.value;
      expect(titleValueBefore, localValue);
      final titleEditableBefore = tester.state<EditableTextState>(
        find.descendant(
          of: _lessonTitleField(),
          matching: find.byType(EditableText),
        ),
      );

      repository.releasePostCreateStructureResponse();
      await _waitForPostCreateReconciliation(tester, repository);

      final titleFieldAfter = tester.widget<TextField>(_lessonTitleField());
      expect(titleFieldAfter.controller, same(titleControllerBefore));
      expect(titleControllerBefore.value, titleValueBefore);
      expect(
        tester.state<EditableTextState>(
          find.descendant(
            of: _lessonTitleField(),
            matching: find.byType(EditableText),
          ),
        ),
        same(titleEditableBefore),
      );
      expect(repository.readLessonContentCalls, session.contentReadCount);
    },
  );

  testWidgets(
    'delayed post-create structure response preserves dirty empty-body session',
    (tester) async {
      final repository = _DelayedPostCreateStudioRepository();
      await _pumpCourseEditor(tester, repository);

      final session = await _createLessonAndWaitForReady(tester, repository);
      final bodyBefore = tester.widget<TextField>(_lessonBodyField());
      final bodyControllerBefore = bodyBefore.controller!;
      final bodyFocusBefore = bodyBefore.focusNode!;
      final bodyEditableBefore = tester.state<EditableTextState>(
        find.descendant(
          of: _lessonBodyField(),
          matching: find.byType(EditableText),
        ),
      );

      await tester.tap(_lessonBodyField());
      tester.testTextInput.updateEditingValue(
        const TextEditingValue(
          text: 'Lokalt lektionsinnehall',
          selection: TextSelection.collapsed(offset: 23),
        ),
      );
      await tester.pump();
      expect(bodyControllerBefore.text, 'Lokalt lektionsinnehall');

      repository.releasePostCreateStructureResponse();
      await _waitForPostCreateReconciliation(tester, repository);

      final bodyAfter = tester.widget<TextField>(_lessonBodyField());
      expect(bodyAfter.controller, same(bodyControllerBefore));
      expect(bodyAfter.focusNode, same(bodyFocusBefore));
      expect(
        tester.state<EditableTextState>(
          find.descendant(
            of: _lessonBodyField(),
            matching: find.byType(EditableText),
          ),
        ),
        same(bodyEditableBefore),
      );
      expect(bodyControllerBefore.text, 'Lokalt lektionsinnehall');
      expect(
        bodyControllerBefore.selection,
        const TextSelection.collapsed(offset: 23),
      );
      expect(bodyFocusBefore.hasPrimaryFocus, isTrue);
      expect(repository.readLessonContentCalls, session.contentReadCount);
    },
  );

  testWidgets(
    'delayed post-create structure response preserves dirty title and body',
    (tester) async {
      final repository = _DelayedPostCreateStudioRepository();
      await _pumpCourseEditor(tester, repository);

      final session = await _createLessonAndWaitForReady(tester, repository);
      await tester.enterText(_lessonTitleField(), 'Lokalt kombinerat namn');
      await tester.enterText(_lessonBodyField(), 'Lokalt kombinerat innehall');
      await tester.pump();

      final bodyControllerBefore = tester
          .widget<TextField>(_lessonBodyField())
          .controller!;

      repository.releasePostCreateStructureResponse();
      await _waitForPostCreateReconciliation(tester, repository);

      expect(
        tester.widget<TextField>(_lessonTitleField()).controller!.text,
        'Lokalt kombinerat namn',
      );
      expect(
        tester.widget<TextField>(_lessonBodyField()).controller,
        same(bodyControllerBefore),
      );
      expect(bodyControllerBefore.text, 'Lokalt kombinerat innehall');
      expect(repository.readLessonContentCalls, session.contentReadCount);
    },
  );

  testWidgets(
    'immediate post-create structure response does not double boot editor',
    (tester) async {
      final repository = _DelayedPostCreateStudioRepository(
        delayPostCreateResponse: false,
      );
      await _pumpCourseEditor(tester, repository);

      final session = await _createLessonAndWaitForReady(tester, repository);
      await _waitForPostCreateReconciliation(tester, repository);
      final bodyField = tester.widget<TextField>(_lessonBodyField());
      final bodyController = bodyField.controller;
      final bodyEditable = tester.state<EditableTextState>(
        find.descendant(
          of: _lessonBodyField(),
          matching: find.byType(EditableText),
        ),
      );

      await tester.pump(const Duration(milliseconds: 100));

      expect(repository.readLessonContentCalls, session.contentReadCount);
      expect(repository.readLessonContentCalls, 1);
      expect(
        tester.widget<TextField>(_lessonBodyField()).controller,
        same(bodyController),
      );
      expect(
        tester.state<EditableTextState>(
          find.descendant(
            of: _lessonBodyField(),
            matching: find.byType(EditableText),
          ),
        ),
        same(bodyEditable),
      );
    },
  );

  testWidgets('equal clean structure response is a control-level no-op', (
    tester,
  ) async {
    final repository = _DelayedPostCreateStudioRepository();
    await _pumpCourseEditor(tester, repository);

    final session = await _createLessonAndWaitForReady(tester, repository);
    final titleBefore = tester.widget<TextField>(_lessonTitleField());
    final titleControllerBefore = titleBefore.controller!;
    final titleValueBefore = titleControllerBefore.value;
    final titleEditableBefore = tester.state<EditableTextState>(
      find.descendant(
        of: _lessonTitleField(),
        matching: find.byType(EditableText),
      ),
    );
    final bodyBefore = tester.widget<TextField>(_lessonBodyField());
    final bodyControllerBefore = bodyBefore.controller!;
    final bodyFocusBefore = bodyBefore.focusNode!;
    final bodyEditableBefore = tester.state<EditableTextState>(
      find.descendant(
        of: _lessonBodyField(),
        matching: find.byType(EditableText),
      ),
    );

    repository.releasePostCreateStructureResponse();
    await _waitForPostCreateReconciliation(tester, repository);

    final titleAfter = tester.widget<TextField>(_lessonTitleField());
    final bodyAfter = tester.widget<TextField>(_lessonBodyField());
    expect(titleAfter.controller, same(titleControllerBefore));
    expect(titleControllerBefore.value, titleValueBefore);
    expect(
      tester.state<EditableTextState>(
        find.descendant(
          of: _lessonTitleField(),
          matching: find.byType(EditableText),
        ),
      ),
      same(titleEditableBefore),
    );
    expect(bodyAfter.controller, same(bodyControllerBefore));
    expect(bodyAfter.focusNode, same(bodyFocusBefore));
    expect(
      tester.state<EditableTextState>(
        find.descendant(
          of: _lessonBodyField(),
          matching: find.byType(EditableText),
        ),
      ),
      same(bodyEditableBefore),
    );
    expect(repository.readLessonContentCalls, session.contentReadCount);
  });

  testWidgets(
    'clean inactive title accepts structure title without body remount',
    (tester) async {
      final repository = _DelayedPostCreateStudioRepository(
        postCreateLessons: const <LessonStudio>[_serverRenamedLesson],
      );
      await _pumpCourseEditor(tester, repository);

      final session = await _createLessonAndWaitForReady(tester, repository);
      final titleControllerBefore = tester
          .widget<TextField>(_lessonTitleField())
          .controller!;
      final bodyBefore = tester.widget<TextField>(_lessonBodyField());
      final bodyControllerBefore = bodyBefore.controller!;
      final bodyFocusBefore = bodyBefore.focusNode!;
      final bodyEditableBefore = tester.state<EditableTextState>(
        find.descendant(
          of: _lessonBodyField(),
          matching: find.byType(EditableText),
        ),
      );

      repository.releasePostCreateStructureResponse();
      await _waitForPostCreateReconciliation(tester, repository);

      expect(
        tester.widget<TextField>(_lessonTitleField()).controller,
        same(titleControllerBefore),
      );
      expect(titleControllerBefore.text, _serverRenamedLesson.lessonTitle);
      final bodyAfter = tester.widget<TextField>(_lessonBodyField());
      expect(bodyAfter.controller, same(bodyControllerBefore));
      expect(bodyAfter.focusNode, same(bodyFocusBefore));
      expect(
        tester.state<EditableTextState>(
          find.descendant(
            of: _lessonBodyField(),
            matching: find.byType(EditableText),
          ),
        ),
        same(bodyEditableBefore),
      );
      expect(repository.readLessonContentCalls, session.contentReadCount);
    },
  );

  testWidgets('clean focused title defers changed structure title', (
    tester,
  ) async {
    final repository = _DelayedPostCreateStudioRepository(
      postCreateLessons: const <LessonStudio>[_serverRenamedLesson],
    );
    await _pumpCourseEditor(tester, repository);

    final session = await _createLessonAndWaitForReady(tester, repository);
    await tester.tap(_lessonTitleField());
    await tester.pump();
    final titleFieldBefore = tester.widget<TextField>(_lessonTitleField());
    final titleControllerBefore = titleFieldBefore.controller!;
    final titleFocusBefore = titleFieldBefore.focusNode!;
    final titleValueBefore = titleControllerBefore.value;
    final titleEditableBefore = tester.state<EditableTextState>(
      find.descendant(
        of: _lessonTitleField(),
        matching: find.byType(EditableText),
      ),
    );
    expect(titleFocusBefore.hasPrimaryFocus, isTrue);

    repository.releasePostCreateStructureResponse();
    await _waitForPostCreateReconciliation(tester, repository);

    final titleAfter = tester.widget<TextField>(_lessonTitleField());
    expect(titleAfter.controller, same(titleControllerBefore));
    expect(titleAfter.focusNode, same(titleFocusBefore));
    expect(titleControllerBefore.value, titleValueBefore);
    expect(titleFocusBefore.hasPrimaryFocus, isTrue);
    expect(
      tester.state<EditableTextState>(
        find.descendant(
          of: _lessonTitleField(),
          matching: find.byType(EditableText),
        ),
      ),
      same(titleEditableBefore),
    );
    expect(repository.readLessonContentCalls, session.contentReadCount);
  });

  testWidgets(
    'missing-target structure response preserves dirty active session',
    (tester) async {
      final repository = _DelayedPostCreateStudioRepository(
        postCreateLessons: const <LessonStudio>[],
      );
      await _pumpCourseEditor(tester, repository);

      final session = await _createLessonAndWaitForReady(tester, repository);
      await tester.enterText(_lessonTitleField(), 'Lokalt osynkat namn');
      await tester.enterText(_lessonBodyField(), 'Lokalt osynkat innehall');
      await tester.pump();
      final bodyBefore = tester.widget<TextField>(_lessonBodyField());
      final bodyControllerBefore = bodyBefore.controller!;
      final bodyFocusBefore = bodyBefore.focusNode!;
      final bodyEditableBefore = tester.state<EditableTextState>(
        find.descendant(
          of: _lessonBodyField(),
          matching: find.byType(EditableText),
        ),
      );

      repository.releasePostCreateStructureResponse();
      await _waitForPostCreateReconciliation(tester, repository);

      expect(
        tester.widget<TextField>(_lessonTitleField()).controller!.text,
        'Lokalt osynkat namn',
      );
      final bodyAfter = tester.widget<TextField>(_lessonBodyField());
      expect(bodyAfter.controller, same(bodyControllerBefore));
      expect(bodyAfter.focusNode, same(bodyFocusBefore));
      expect(bodyControllerBefore.text, 'Lokalt osynkat innehall');
      expect(
        tester.state<EditableTextState>(
          find.descendant(
            of: _lessonBodyField(),
            matching: find.byType(EditableText),
          ),
        ),
        same(bodyEditableBefore),
      );
      expect(repository.readLessonContentCalls, session.contentReadCount);
    },
  );

  testWidgets(
    'save acknowledgement succeeds after deferred structure response',
    (tester) async {
      final repository = _DelayedPostCreateStudioRepository();
      await _pumpCourseEditor(tester, repository);

      final session = await _createLessonAndWaitForReady(tester, repository);
      await tester.enterText(_lessonTitleField(), 'Namn som ska sparas');
      await tester.enterText(_lessonBodyField(), 'Innehall som ska sparas');
      await tester.pump();
      final bodyBefore = tester.widget<TextField>(_lessonBodyField());
      final bodyControllerBefore = bodyBefore.controller!;
      final bodyFocusBefore = bodyBefore.focusNode!;
      final bodyEditableBefore = tester.state<EditableTextState>(
        find.descendant(
          of: _lessonBodyField(),
          matching: find.byType(EditableText),
        ),
      );

      repository.releasePostCreateStructureResponse();
      await _waitForPostCreateReconciliation(tester, repository);
      final saveButton = find.text('Spara lektionsinnehåll');
      await tester.ensureVisible(saveButton);
      await tester.pump();
      await tester.tap(saveButton);
      await _pumpUntil(
        tester,
        () =>
            repository.updateLessonContentCalls == 1 &&
            repository.updateLessonStructureCalls == 1,
        reason: 'save acknowledgement did not complete',
      );

      final bodyAfter = tester.widget<TextField>(_lessonBodyField());
      expect(bodyAfter.controller, same(bodyControllerBefore));
      expect(bodyAfter.focusNode, same(bodyFocusBefore));
      expect(bodyControllerBefore.text, 'Innehall som ska sparas');
      expect(
        tester.state<EditableTextState>(
          find.descendant(
            of: _lessonBodyField(),
            matching: find.byType(EditableText),
          ),
        ),
        same(bodyEditableBefore),
      );
      expect(repository.lastSavedTitle, 'Namn som ska sparas');
      expect(repository.readLessonContentCalls, session.contentReadCount);
    },
  );
}

Finder _lessonTitleField() {
  return find.byWidgetPredicate(
    (widget) =>
        widget is TextField && widget.decoration?.labelText == 'Lektionstitel',
    description: 'lesson title TextField',
  );
}

Finder _lessonBodyField() {
  return find.byKey(const ValueKey<String>('lesson_document_editor_node_0'));
}

Future<void> _pumpCourseEditor(
  WidgetTester tester,
  _DelayedPostCreateStudioRepository repository,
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

  await _pumpUntil(
    tester,
    () => repository.listCourseLessonsCalls == 1,
    reason: 'initial lesson structure load did not complete',
  );
  expect(find.text('Inga lektioner ännu.'), findsOneWidget);
}

Future<_ReadyEditorSession> _createLessonAndWaitForReady(
  WidgetTester tester,
  _DelayedPostCreateStudioRepository repository,
) async {
  final readsBeforeCreate = repository.readLessonContentCalls;
  final addLessonButton = find.widgetWithText(
    OutlinedButton,
    'Lägg till lektion',
  );
  expect(addLessonButton, findsWidgets);
  await tester.ensureVisible(addLessonButton.first);
  await tester.pump();
  await tester.tap(addLessonButton.first);

  await _pumpUntil(
    tester,
    () =>
        repository.postCreateStructureRequested &&
        _lessonTitleField().evaluate().isNotEmpty &&
        _lessonBodyField().evaluate().isNotEmpty,
    reason: 'new lesson editor did not become ready before reconciliation',
  );
  expect(repository.readLessonContentCalls, readsBeforeCreate + 1);
  return _ReadyEditorSession(
    contentReadCount: repository.readLessonContentCalls,
  );
}

Future<void> _waitForPostCreateReconciliation(
  WidgetTester tester,
  _DelayedPostCreateStudioRepository repository,
) async {
  await _pumpUntil(
    tester,
    () =>
        repository.postCreateStructureCompleted &&
        _lessonTitleField().evaluate().isNotEmpty &&
        _lessonBodyField().evaluate().isNotEmpty,
    reason: 'post-create reconciliation did not settle',
  );
}

Future<void> _pumpUntil(
  WidgetTester tester,
  bool Function() predicate, {
  required String reason,
}) async {
  for (var attempt = 0; attempt < 80; attempt += 1) {
    await tester.pump(const Duration(milliseconds: 20));
    if (predicate()) return;
  }
  fail(reason);
}

class _ReadyEditorSession {
  const _ReadyEditorSession({required this.contentReadCount});

  final int contentReadCount;
}

class _DelayedPostCreateStudioRepository extends StudioRepository {
  _DelayedPostCreateStudioRepository({
    this.delayPostCreateResponse = true,
    this.postCreateLessons = const <LessonStudio>[_createdLesson],
  }) : super(
         client: ApiClient(
           baseUrl: 'https://api.test',
           tokenStorage: _FakeTokenStorage(),
         ),
       );

  final Completer<List<LessonStudio>> _postCreateStructure =
      Completer<List<LessonStudio>>();
  int listCourseLessonsCalls = 0;
  int readLessonContentCalls = 0;
  int updateLessonContentCalls = 0;
  int updateLessonStructureCalls = 0;
  bool postCreateStructureRequested = false;
  bool postCreateStructureCompleted = false;
  final bool delayPostCreateResponse;
  final List<LessonStudio> postCreateLessons;
  String? lastSavedTitle;

  @override
  Future<StudioStatus> fetchStatus() async {
    return const StudioStatus(isTeacher: true, hasApplication: false);
  }

  @override
  Future<List<CourseStudio>> myCourses() async => const [_course];

  @override
  Future<List<CourseFamilyStudio>> myCourseFamilies() async => [_courseFamily];

  @override
  Future<CourseStudio> fetchCourseMeta(String courseId) async => _course;

  @override
  Future<StudioCoursePublicContent> fetchCoursePublicContent(
    String courseId,
  ) async {
    return const StudioCoursePublicContent(
      courseId: 'course-1',
      description: 'Test course',
    );
  }

  @override
  Future<List<LessonStudio>> listCourseLessons(String courseId) async {
    listCourseLessonsCalls += 1;
    if (listCourseLessonsCalls == 1) {
      return const <LessonStudio>[];
    }
    postCreateStructureRequested = true;
    final result = delayPostCreateResponse
        ? await _postCreateStructure.future
        : postCreateLessons;
    postCreateStructureCompleted = true;
    return result;
  }

  void releasePostCreateStructureResponse() {
    if (_postCreateStructure.isCompleted) return;
    _postCreateStructure.complete(postCreateLessons);
  }

  @override
  Future<LessonStudio> createLessonStructure({
    required String courseId,
    required String lessonTitle,
    int position = 0,
    String? specialOfferDependencyConfirmationHash,
  }) async {
    return _createdLesson;
  }

  @override
  Future<List<StudioLessonExercise>> listLessonExercises(
    String lessonId,
  ) async {
    return const <StudioLessonExercise>[];
  }

  @override
  Future<List<StudioLessonMediaItem>> listLessonMedia(String lessonId) async {
    return const <StudioLessonMediaItem>[];
  }

  @override
  Future<StudioLessonContentRead> readLessonContent(String id) async {
    readLessonContentCalls += 1;
    return StudioLessonContentRead(
      lessonId: id,
      contentDocument: LessonDocument.empty(),
      media: const <StudioLessonContentMediaItem>[],
      etag: 'etag-$readLessonContentCalls',
    );
  }

  @override
  Future<StudioLessonContentWriteResult> updateLessonContent(
    String id, {
    required LessonDocument contentDocument,
    required String ifMatch,
  }) async {
    updateLessonContentCalls += 1;
    return StudioLessonContentWriteResult(
      lessonId: id,
      contentDocument: contentDocument,
      etag: 'etag-saved-$updateLessonContentCalls',
    );
  }

  @override
  Future<LessonStudio> updateLessonStructure(
    String id, {
    required String lessonTitle,
    int position = 0,
    String? specialOfferDependencyConfirmationHash,
  }) async {
    updateLessonStructureCalls += 1;
    lastSavedTitle = lessonTitle;
    return _createdLesson.copyWith(
      id: id,
      lessonTitle: lessonTitle,
      position: position,
    );
  }
}

class _ExerciseAppendStudioRepository
    extends _DelayedPostCreateStudioRepository {
  _ExerciseAppendStudioRepository() : super(delayPostCreateResponse: false);

  final exerciseReads = <String>[];
  final exercises = <String, StudioLessonExercise>{
    'sibling': StudioLessonExercise(
      id: 'sibling',
      lessonId: _createdLesson.id,
      exerciseTitle: 'Tidigare övning',
      position: 2,
      unlockOffsetDays: 0,
    ),
  };
  LessonDocument exerciseContent = LessonDocument.empty();

  @override
  Future<List<StudioLessonExercise>> listLessonExercises(
    String lessonId,
  ) async => exercises.values
      .where((exercise) => exercise.lessonId == lessonId)
      .toList();

  @override
  Future<StudioLessonExercise> createLessonExercise({
    required String lessonId,
    required String exerciseTitle,
    int unlockOffsetDays = 0,
  }) async => exercises['exercise-created'] = StudioLessonExercise(
    id: 'exercise-created',
    lessonId: lessonId,
    exerciseTitle: exerciseTitle,
    position: 3,
    unlockOffsetDays: unlockOffsetDays,
  );

  @override
  Future<StudioExerciseContentRead> readExerciseContent(String id) async {
    exerciseReads.add(id);
    return StudioExerciseContentRead(
      exerciseId: id,
      contentDocument: exerciseContent,
      media: const [],
      etag: 'exercise-etag',
    );
  }

  @override
  Future<StudioExerciseContentWriteResult> updateExerciseContent(
    String id, {
    required LessonDocument contentDocument,
    required String ifMatch,
  }) async {
    expect(id, 'exercise-created');
    exerciseContent = contentDocument;
    return StudioExerciseContentWriteResult(
      exerciseId: id,
      contentDocument: contentDocument,
      etag: 'saved-exercise-etag',
    );
  }

  @override
  Future<StudioLessonExercise> updateLessonExerciseStructure(
    String exerciseId, {
    required String exerciseTitle,
  }) async => exercises[exerciseId] = exercises[exerciseId]!.copyWith(
    exerciseTitle: exerciseTitle,
  );
}

const CourseStudio _course = CourseStudio(
  id: 'course-1',
  title: 'Test course',
  slug: 'test-course',
  courseGroupId: 'family-1',
  groupPosition: 0,
  coverMediaId: null,
  cover: null,
  priceAmountCents: 10000,
  requiredEnrollmentSource: 'purchase',
);

final CourseFamilyStudio _courseFamily = CourseFamilyStudio(
  id: 'family-1',
  name: 'Test family',
  teacherId: 'teacher-1',
  createdAt: DateTime.utc(2024),
  courseCount: 1,
);

const LessonStudio _createdLesson = LessonStudio(
  id: 'lesson-created',
  courseId: 'course-1',
  lessonTitle: 'Ny lektion',
  position: 1,
);

const LessonStudio _serverRenamedLesson = LessonStudio(
  id: 'lesson-created',
  courseId: 'course-1',
  lessonTitle: 'Servernamn efter strukturändring',
  position: 1,
);

class _FakeTokenStorage implements TokenStorage {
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
