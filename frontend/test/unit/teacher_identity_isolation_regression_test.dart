import 'dart:async';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/data/models/profile.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/home/application/home_entry_view_provider.dart';
import 'package:aveli/features/home/data/home_entry_view_repository.dart';
import 'package:aveli/features/studio/application/studio_providers.dart'
    as studio_providers;
import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/features/studio/data/studio_repository.dart';
import 'package:aveli/features/studio/presentation/lesson_media_preview_cache.dart';
import 'package:aveli/features/teacher_identity/application/teacher_identity_providers.dart';
import 'package:aveli/features/teacher_identity/data/teacher_identity_repository.dart';

class _MockAuthRepository extends Mock implements AuthRepository {}

class _MockHomeEntryViewRepository extends Mock
    implements HomeEntryViewRepository {}

class _MockStudioRepository extends Mock implements StudioRepository {}

class _MockTeacherIdentityRepository extends Mock
    implements TeacherIdentityRepository {}

class _MutableAuthController extends AuthController {
  factory _MutableAuthController(AuthState initialState) {
    return _MutableAuthController._(initialState, AuthHttpObserver());
  }

  _MutableAuthController._(AuthState initialState, this._observer)
    : super(_MockAuthRepository(), _observer) {
    state = initialState;
  }

  final AuthHttpObserver _observer;

  void setTeacherIdentity(String teacherId, int generation) {
    state = _authState(teacherId, generation);
  }

  @override
  void dispose() {
    super.dispose();
    _observer.dispose();
  }
}

const _teacherEntryState = EntryState(
  canEnterApp: true,
  onboardingState: 'completed',
  onboardingCompleted: true,
  membershipActive: true,
  needsOnboarding: false,
  needsPayment: false,
  role: 'teacher',
);

void _noopProgress(UploadProgress progress) {}

void main() {
  setUpAll(() {
    registerFallbackValue(CancelToken());
    registerFallbackValue(Uint8List(0));
    registerFallbackValue(<String>[]);
    registerFallbackValue(_noopProgress);
  });

  group('teacher identity isolation', () {
    test(
      'Home entry rejects delayed Teacher A data after Teacher B login',
      () async {
        final auth = _MutableAuthController(_authState('teacher-a', 1));
        final repository = _MockHomeEntryViewRepository();
        final teacherA = Completer<HomeEntryViewPayload>();
        final teacherB = Completer<HomeEntryViewPayload>();
        var calls = 0;

        when(() => repository.fetchHomeEntryView()).thenAnswer((_) {
          calls += 1;
          return calls == 1 ? teacherA.future : teacherB.future;
        });

        final container = _container(
          auth,
          overrides: [
            homeEntryViewRepositoryProvider.overrideWith((ref) => repository),
          ],
        );
        final subscription = container.listen(
          homeEntryViewProvider,
          (previous, next) {},
        );
        addTearDown(subscription.close);

        final firstRead = container.read(homeEntryViewProvider.future);
        await _flushEventQueue();
        expect(calls, 1);

        auth.setTeacherIdentity('teacher-b', 2);
        await _flushEventQueue();
        expect(calls, 2);

        final secondRead = container.read(homeEntryViewProvider.future);
        teacherB.complete(_homePayload('teacher-b'));
        final resolvedB = await secondRead;
        expect(resolvedB.continueLearning.target?.lessonId, 'lesson-teacher-b');
        expect(resolvedB.classrooms.single.classroomId, 'classroom-teacher-b');
        expect(
          resolvedB.celestialTimeline.events.single.action.specialOfferId,
          'offer-teacher-b',
        );

        teacherA.complete(_homePayload('teacher-a'));
        await firstRead;
        await _flushEventQueue();

        final current = container.read(homeEntryViewProvider).requireValue;
        expect(current.continueLearning.target?.lessonId, 'lesson-teacher-b');
        expect(current.classrooms.single.classroomId, 'classroom-teacher-b');
        expect(
          current.celestialTimeline.events.single.action.specialOfferId,
          'offer-teacher-b',
        );
      },
    );

    test(
      'Home entry also isolates Teacher B logout/login back to Teacher A',
      () async {
        final auth = _MutableAuthController(_authState('teacher-b', 1));
        final repository = _MockHomeEntryViewRepository();
        final teacherB = Completer<HomeEntryViewPayload>();
        final teacherA = Completer<HomeEntryViewPayload>();
        var calls = 0;

        when(() => repository.fetchHomeEntryView()).thenAnswer((_) {
          calls += 1;
          return calls == 1 ? teacherB.future : teacherA.future;
        });

        final container = _container(
          auth,
          overrides: [
            homeEntryViewRepositoryProvider.overrideWith((ref) => repository),
          ],
        );
        final subscription = container.listen(
          homeEntryViewProvider,
          (previous, next) {},
        );
        addTearDown(subscription.close);

        final firstRead = container.read(homeEntryViewProvider.future);
        await _flushEventQueue();
        auth.setTeacherIdentity('teacher-a', 2);
        await _flushEventQueue();

        final secondRead = container.read(homeEntryViewProvider.future);
        teacherA.complete(_homePayload('teacher-a'));
        expect(
          (await secondRead).continueLearning.target?.lessonId,
          'lesson-teacher-a',
        );

        teacherB.complete(_homePayload('teacher-b'));
        await firstRead;
        await _flushEventQueue();

        expect(
          container
              .read(homeEntryViewProvider)
              .requireValue
              .continueLearning
              .target
              ?.lessonId,
          'lesson-teacher-a',
        );
      },
    );

    test(
      'rapid Home switching keeps only the latest authenticated teacher',
      () async {
        final auth = _MutableAuthController(_authState('teacher-a', 1));
        final repository = _MockHomeEntryViewRepository();
        final teacherA = Completer<HomeEntryViewPayload>();
        final teacherB = Completer<HomeEntryViewPayload>();
        final teacherC = Completer<HomeEntryViewPayload>();
        var calls = 0;

        when(() => repository.fetchHomeEntryView()).thenAnswer((_) {
          calls += 1;
          return switch (calls) {
            1 => teacherA.future,
            2 => teacherB.future,
            _ => teacherC.future,
          };
        });

        final container = _container(
          auth,
          overrides: [
            homeEntryViewRepositoryProvider.overrideWith((ref) => repository),
          ],
        );
        final subscription = container.listen(
          homeEntryViewProvider,
          (previous, next) {},
        );
        addTearDown(subscription.close);

        final readA = container.read(homeEntryViewProvider.future);
        await _flushEventQueue();
        auth.setTeacherIdentity('teacher-b', 2);
        await _flushEventQueue();
        final readB = container.read(homeEntryViewProvider.future);
        auth.setTeacherIdentity('teacher-c', 3);
        await _flushEventQueue();
        final readC = container.read(homeEntryViewProvider.future);

        teacherC.complete(_homePayload('teacher-c'));
        expect(
          (await readC).continueLearning.target?.lessonId,
          'lesson-teacher-c',
        );

        teacherA.complete(_homePayload('teacher-a'));
        teacherB.complete(_homePayload('teacher-b'));
        await Future.wait([readA, readB]);
        await _flushEventQueue();

        expect(
          container
              .read(homeEntryViewProvider)
              .requireValue
              .continueLearning
              .target
              ?.lessonId,
          'lesson-teacher-c',
        );
      },
    );

    test(
      'Studio course, family, my-courses, and offer providers are session scoped',
      () async {
        final auth = _MutableAuthController(_authState('teacher-a', 1));
        final repository = _MockStudioRepository();
        final coursesA = Completer<List<CourseStudio>>();
        final coursesB = Completer<List<CourseStudio>>();
        var courseCalls = 0;
        when(() => repository.myCourses()).thenAnswer((_) {
          courseCalls += 1;
          return courseCalls == 1 ? coursesA.future : coursesB.future;
        });

        final container = _container(
          auth,
          overrides: [
            studio_providers.studioRepositoryProvider.overrideWith(
              (ref) => repository,
            ),
          ],
        );
        final subscription = container.listen(
          studio_providers.studioCoursesProvider,
          (previous, next) {},
        );
        addTearDown(subscription.close);

        final readA = container.read(
          studio_providers.studioCoursesProvider.future,
        );
        await _flushEventQueue();
        auth.setTeacherIdentity('teacher-b', 2);
        await _flushEventQueue();
        final readB = container.read(
          studio_providers.studioCoursesProvider.future,
        );

        coursesB.complete([_course('teacher-b')]);
        expect((await readB).single.id, 'course-teacher-b');
        coursesA.complete([_course('teacher-a')]);
        await readA;
        await _flushEventQueue();
        expect(
          container
              .read(studio_providers.studioCoursesProvider)
              .requireValue
              .single
              .id,
          'course-teacher-b',
        );

        await _expectStudioFamilyIsolation();
        await _expectStudioMyCoursesIsolation();
        await _expectStudioOfferIsolation();
      },
    );

    test(
      'Teacher identity editor rejects delayed previous-teacher payloads',
      () async {
        final auth = _MutableAuthController(_authState('teacher-a', 1));
        final repository = _MockTeacherIdentityRepository();
        final teacherA = Completer<TeacherIdentityEditorProfile>();
        final teacherB = Completer<TeacherIdentityEditorProfile>();
        var calls = 0;

        when(() => repository.fetchEditorIdentity()).thenAnswer((_) {
          calls += 1;
          return calls == 1 ? teacherA.future : teacherB.future;
        });

        final container = _container(
          auth,
          overrides: [
            teacherIdentityRepositoryProvider.overrideWith((ref) => repository),
          ],
        );
        final subscription = container.listen(
          teacherIdentityEditorProvider,
          (previous, next) {},
        );
        addTearDown(subscription.close);

        final firstRead = container.read(teacherIdentityEditorProvider.future);
        await _flushEventQueue();
        auth.setTeacherIdentity('teacher-b', 2);
        await _flushEventQueue();

        final secondRead = container.read(teacherIdentityEditorProvider.future);
        teacherB.complete(_teacherIdentity('teacher-b'));
        expect((await secondRead).teacherId, 'teacher-b');

        teacherA.complete(_teacherIdentity('teacher-a'));
        await firstRead;
        await _flushEventQueue();

        expect(
          container.read(teacherIdentityEditorProvider).requireValue.teacherId,
          'teacher-b',
        );
      },
    );

    test(
      'Studio upload queue is disposed and reset on session switch',
      () async {
        final auth = _MutableAuthController(_authState('teacher-a', 1));
        final repository = _MockStudioRepository();
        final upload = Completer<StudioLessonMediaItem>();

        when(
          () => repository.uploadLessonMedia(
            lessonId: any(named: 'lessonId'),
            data: any(named: 'data'),
            filename: any(named: 'filename'),
            contentType: any(named: 'contentType'),
            mediaType: any(named: 'mediaType'),
            onProgress: any(named: 'onProgress'),
            cancelToken: any(named: 'cancelToken'),
          ),
        ).thenAnswer((_) => upload.future);

        final container = _container(
          auth,
          overrides: [
            studio_providers.studioRepositoryProvider.overrideWith(
              (ref) => repository,
            ),
          ],
        );
        final subscription = container.listen(
          studio_providers.studioUploadQueueProvider,
          (previous, next) {},
        );
        addTearDown(subscription.close);

        final oldQueue = container.read(
          studio_providers.studioUploadQueueProvider.notifier,
        );
        oldQueue.enqueueUpload(
          courseId: 'course-teacher-a',
          lessonId: 'lesson-teacher-a',
          data: Uint8List.fromList([1, 2, 3]),
          filename: 'teacher-a.wav',
          contentType: 'audio/wav',
          mediaType: 'audio',
        );
        await _flushEventQueue();
        expect(
          container.read(studio_providers.studioUploadQueueProvider),
          isNotEmpty,
        );

        auth.setTeacherIdentity('teacher-b', 2);
        await _flushEventQueue();

        expect(
          container.read(studio_providers.studioUploadQueueProvider),
          isEmpty,
        );
        expect(
          () => oldQueue.enqueueUpload(
            courseId: 'course-teacher-a',
            lessonId: 'lesson-teacher-a',
            data: Uint8List.fromList([4]),
            filename: 'stale.wav',
            contentType: 'audio/wav',
            mediaType: 'audio',
          ),
          throwsStateError,
        );

        upload.complete(_lessonMedia('teacher-a'));
        await _flushEventQueue();
        expect(
          container.read(studio_providers.studioUploadQueueProvider),
          isEmpty,
        );
      },
    );

    test(
      'lesson media preview cache cannot write Teacher A media after Teacher B login',
      () async {
        final auth = _MutableAuthController(_authState('teacher-a', 1));
        final repository = _MockStudioRepository();
        final previewsA = Completer<StudioLessonMediaPreviewBatch>();
        final previewsB = Completer<StudioLessonMediaPreviewBatch>();
        var calls = 0;

        when(() => repository.fetchLessonMediaPreviews(any())).thenAnswer((_) {
          calls += 1;
          return calls == 1 ? previewsA.future : previewsB.future;
        });

        final container = _container(
          auth,
          overrides: [
            studio_providers.studioRepositoryProvider.overrideWith(
              (ref) => repository,
            ),
          ],
        );
        final subscription = container.listen(
          lessonMediaPreviewCacheProvider,
          (previous, next) {},
        );
        addTearDown(subscription.close);

        final cacheA = container.read(lessonMediaPreviewCacheProvider);
        final readA = cacheA.getPreview('shared-media');
        await _flushEventQueue();
        expect(calls, 1);

        auth.setTeacherIdentity('teacher-b', 2);
        await _flushEventQueue();
        expect(await readA, isNull);
        expect(cacheA.peek('shared-media'), isNull);

        final cacheB = container.read(lessonMediaPreviewCacheProvider);
        final readB = cacheB.getPreview('shared-media');
        await _flushEventQueue();
        expect(calls, 2);

        previewsB.complete(_previewBatch('teacher-b'));
        expect((await readB)?.visualUrl, 'https://cdn.example/teacher-b.jpg');

        previewsA.complete(_previewBatch('teacher-a'));
        await _flushEventQueue();

        expect(
          cacheB.peek('shared-media')?.visualUrl,
          'https://cdn.example/teacher-b.jpg',
        );
      },
    );
  });
}

ProviderContainer _container(
  _MutableAuthController auth, {
  List<Override> overrides = const <Override>[],
}) {
  final container = ProviderContainer(
    overrides: [
      authControllerProvider.overrideWith((ref) => auth),
      ...overrides,
    ],
  );
  addTearDown(container.dispose);
  return container;
}

Future<void> _expectStudioFamilyIsolation() async {
  final auth = _MutableAuthController(_authState('teacher-a', 1));
  final repository = _MockStudioRepository();
  final familyA = Completer<List<CourseFamilyStudio>>();
  final familyB = Completer<List<CourseFamilyStudio>>();
  var calls = 0;

  when(() => repository.myCourseFamilies()).thenAnswer((_) {
    calls += 1;
    return calls == 1 ? familyA.future : familyB.future;
  });

  final container = _container(
    auth,
    overrides: [
      studio_providers.studioRepositoryProvider.overrideWith(
        (ref) => repository,
      ),
    ],
  );
  final subscription = container.listen(
    studio_providers.studioCourseFamiliesProvider,
    (previous, next) {},
  );
  addTearDown(subscription.close);

  final readA = container.read(
    studio_providers.studioCourseFamiliesProvider.future,
  );
  await _flushEventQueue();
  auth.setTeacherIdentity('teacher-b', 2);
  await _flushEventQueue();
  final readB = container.read(
    studio_providers.studioCourseFamiliesProvider.future,
  );

  familyB.complete([_family('teacher-b')]);
  expect((await readB).single.id, 'family-teacher-b');
  familyA.complete([_family('teacher-a')]);
  await readA;
  await _flushEventQueue();
  expect(
    container
        .read(studio_providers.studioCourseFamiliesProvider)
        .requireValue
        .single
        .id,
    'family-teacher-b',
  );
}

Future<void> _expectStudioMyCoursesIsolation() async {
  final auth = _MutableAuthController(_authState('teacher-a', 1));
  final repository = _MockStudioRepository();
  final coursesA = Completer<List<CourseStudio>>();
  final coursesB = Completer<List<CourseStudio>>();
  var calls = 0;

  when(() => repository.myCourses()).thenAnswer((_) {
    calls += 1;
    return calls == 1 ? coursesA.future : coursesB.future;
  });

  final container = _container(
    auth,
    overrides: [
      studio_providers.studioRepositoryProvider.overrideWith(
        (ref) => repository,
      ),
    ],
  );
  final subscription = container.listen(
    studio_providers.myCoursesProvider,
    (previous, next) {},
  );
  addTearDown(subscription.close);

  final readA = container.read(studio_providers.myCoursesProvider.future);
  await _flushEventQueue();
  auth.setTeacherIdentity('teacher-b', 2);
  await _flushEventQueue();
  final readB = container.read(studio_providers.myCoursesProvider.future);

  coursesB.complete([_course('teacher-b')]);
  expect((await readB).single.id, 'course-teacher-b');
  coursesA.complete([_course('teacher-a')]);
  await readA;
  await _flushEventQueue();
  expect(
    container.read(studio_providers.myCoursesProvider).requireValue.single.id,
    'course-teacher-b',
  );
}

Future<void> _expectStudioOfferIsolation() async {
  final auth = _MutableAuthController(_authState('teacher-a', 1));
  final repository = _MockStudioRepository();
  final offerA = Completer<SpecialOfferExecutionState?>();
  final offerB = Completer<SpecialOfferExecutionState?>();
  var calls = 0;

  when(() => repository.fetchCurrentSpecialOfferExecutionState()).thenAnswer((
    _,
  ) {
    calls += 1;
    return calls == 1 ? offerA.future : offerB.future;
  });

  final container = _container(
    auth,
    overrides: [
      studio_providers.studioRepositoryProvider.overrideWith(
        (ref) => repository,
      ),
    ],
  );
  final subscription = container.listen(
    studio_providers.teacherSpecialOfferExecutionProvider,
    (previous, next) {},
  );
  addTearDown(subscription.close);

  final readA = container.read(
    studio_providers.teacherSpecialOfferExecutionProvider.future,
  );
  await _flushEventQueue();
  auth.setTeacherIdentity('teacher-b', 2);
  await _flushEventQueue();
  final readB = container.read(
    studio_providers.teacherSpecialOfferExecutionProvider.future,
  );

  offerB.complete(_offer('teacher-b'));
  expect((await readB)?.specialOfferId, 'offer-teacher-b');
  offerA.complete(_offer('teacher-a'));
  await readA;
  await _flushEventQueue();
  expect(
    container
        .read(studio_providers.teacherSpecialOfferExecutionProvider)
        .requireValue
        ?.specialOfferId,
    'offer-teacher-b',
  );
}

Future<void> _flushEventQueue() async {
  await Future<void>.delayed(Duration.zero);
  await Future<void>.delayed(Duration.zero);
}

AuthState _authState(String teacherId, int generation) {
  return AuthState(
    profile: _profile(teacherId),
    entryState: _teacherEntryState,
    hasStoredToken: true,
    sessionUserId: teacherId,
    sessionGeneration: generation,
  );
}

Profile _profile(String teacherId) {
  return Profile(
    id: teacherId,
    email: '$demo-50b31c5@example.invalid',
    createdAt: DateTime.utc(2024),
    updatedAt: DateTime.utc(2024),
    displayName: 'Teacher $teacherId',
  );
}

HomeEntryViewPayload _homePayload(String teacherId) {
  return HomeEntryViewPayload(
    continueLearning: HomeEntryContinueLearning(
      status: 'available',
      target: HomeEntryContinueLearningTarget(
        courseId: 'course-$teacherId',
        lessonId: 'lesson-$teacherId',
        courseTitle: 'Course $teacherId',
        lessonTitle: 'Lesson $teacherId',
      ),
      resumeState: null,
      cta: HomeEntryCta(
        type: 'primary',
        label: 'Continue',
        enabled: true,
        action: HomeEntryCtaAction(
          type: 'lesson',
          lessonId: 'lesson-$teacherId',
        ),
        reasonCode: null,
        reasonText: null,
      ),
      reasonCode: null,
      reasonText: null,
    ),
    celestialTimeline: HomeEntryCelestialTimeline(
      windowStartAt: DateTime.utc(2024),
      windowEndAt: DateTime.utc(2024, 1, 2),
      events: [
        HomeEntryCelestialEvent(
          eventId: 'event-$teacherId',
          category: 'special_offer',
          kind: 'special_offer',
          title: 'Offer $teacherId',
          subtitle: 'Offer subtitle $teacherId',
          occursAt: DateTime.utc(2024),
          state: 'current',
          isNext: true,
          action: HomeEntryCelestialAction(
            type: 'open_special_offer',
            enabled: true,
            labelTextId: null,
            label: 'Open offer',
            target: <String, dynamic>{'special_offer_id': 'offer-$teacherId'},
          ),
          courseId: null,
          lessonId: null,
        ),
      ],
    ),
    ongoingCourses: const <HomeEntryOngoingCourse>[],
    classrooms: [
      HomeEntryClassroom(
        classroomId: 'classroom-$teacherId',
        courseGroupId: 'family-$teacherId',
        title: 'Classroom $teacherId',
        visibility: 'visible',
        orderIndex: 0,
        authorizedCourseCount: 1,
        notificationIndicator: const HomeEntryClassroomNotificationIndicator(
          state: 'none',
          count: 0,
          reasonCode: null,
        ),
        action: HomeEntryClassroomAction(
          type: 'open_classroom',
          classroomId: 'classroom-$teacherId',
          route: '/studio/classrooms/classroom-$teacherId',
        ),
      ),
    ],
  );
}

CourseStudio _course(String teacherId) {
  return CourseStudio(
    id: 'course-$teacherId',
    title: 'Course $teacherId',
    slug: 'course-$teacherId',
    courseGroupId: 'family-$teacherId',
    groupPosition: 0,
    coverMediaId: null,
    cover: null,
    priceAmountCents: null,
  );
}

CourseFamilyStudio _family(String teacherId) {
  return CourseFamilyStudio(
    id: 'family-$teacherId',
    name: 'Family $teacherId',
    teacherId: teacherId,
    createdAt: DateTime.utc(2024),
    courseCount: 1,
  );
}

SpecialOfferExecutionState _offer(String teacherId) {
  return SpecialOfferExecutionState(
    specialOfferId: 'offer-$teacherId',
    activeOutputId: null,
    activeMediaAssetId: null,
    activeCompositorVersion: null,
    activeOutputWidth: null,
    activeOutputHeight: null,
    activeOutputAspectRatio: null,
    stateHash: 'hash-$teacherId',
    productTitle: 'Offer $teacherId',
    productDescription: null,
    productTagline: null,
    attemptId: null,
    status: 'draft',
    textId: null,
    sourceCount: 0,
    overwriteApplied: false,
    imageCurrent: false,
    imageRequired: false,
    priceAmountCents: 0,
    priceCurrency: 'SEK',
    formattedPrice: '0 kr',
    sellable: false,
    lifecycleStatus: 'draft',
    checkoutReady: false,
    activationReady: false,
    activationBlockedReason: null,
    prepared: false,
    preparedAt: null,
    commerceStatus: null,
    blockedReason: null,
    productTitleReady: true,
    productDescriptionReady: true,
    productSurfaceReadyForPrepare: true,
    productSurfaceReadyForDiscovery: true,
    courseIds: ['course-$teacherId'],
    image: null,
    letterImageUrl: null,
    packageDescriptionCurrent: null,
  );
}

TeacherIdentityEditorProfile _teacherIdentity(String teacherId) {
  return TeacherIdentityEditorProfile(
    teacherId: teacherId,
    shortBio: 'Bio $teacherId',
    published: true,
    blocks: const <TeacherIdentityEditorBlock>[],
  );
}

StudioLessonMediaItem _lessonMedia(String teacherId) {
  return StudioLessonMediaItem(
    lessonMediaId: 'media-$teacherId',
    lessonId: 'lesson-$teacherId',
    position: 0,
    mediaType: 'audio',
    state: 'ready',
    previewReady: true,
  );
}

StudioLessonMediaPreviewBatch _previewBatch(String teacherId) {
  return StudioLessonMediaPreviewBatch(
    items: [
      StudioLessonMediaPreviewItem(
        lessonMediaId: 'shared-media',
        mediaType: 'image',
        assetState: 'ready',
        authoritativeEditorReady: true,
        previewUrl: 'https://cdn.example/$teacherId.jpg',
      ),
    ],
  );
}
