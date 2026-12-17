import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/public_content_api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/features/courses/data/lesson_view_surface.dart';

final coursesRepositoryProvider = Provider<CoursesRepository>((ref) {
  final client = ref.watch(apiClientProvider);
  return CoursesRepository(client: client);
});

final publicCourseCatalogRepositoryProvider = Provider<CoursesRepository>((
  ref,
) {
  final client = ref.watch(publicContentApiClientProvider);
  return CoursesRepository(client: client);
});

final coursesProvider = FutureProvider<List<CourseSummary>>((ref) async {
  final repo = ref.watch(publicCourseCatalogRepositoryProvider);
  return repo.fetchPublishedCourses();
});

final myCoursesProvider = AutoDisposeFutureProvider<List<CourseSummary>>((
  ref,
) async {
  ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
  final repo = ref.watch(coursesRepositoryProvider);
  return repo.myEnrolledCourses();
});

final ownedCourseIdsProvider = Provider.autoDispose<Set<String>>((ref) {
  final isAuthenticated = ref.watch(
    authSessionScopeProvider.select((scope) => scope.isAuthenticated),
  );
  if (!isAuthenticated) {
    return const <String>{};
  }
  final courses = ref.watch(myCoursesProvider).valueOrNull;
  if (courses == null || courses.isEmpty) {
    return const <String>{};
  }
  return {for (final course in courses) course.id};
});

final introSelectionStateProvider =
    FutureProvider.autoDispose<IntroSelectionStateData>((ref) async {
      ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
      final repo = ref.watch(coursesRepositoryProvider);
      return repo.fetchIntroSelectionState();
    });

final courseDetailProvider =
    AutoDisposeFutureProvider.family<CourseDetailData, String>((
      ref,
      slug,
    ) async {
      final repo = ref.watch(publicCourseCatalogRepositoryProvider);
      return repo.fetchCourseDetailBySlug(slug);
    });

final publicCourseEntryViewProvider =
    AutoDisposeFutureProvider.family<CourseEntryViewData, String>((
      ref,
      courseIdOrSlug,
    ) async {
      final repo = ref.watch(publicCourseCatalogRepositoryProvider);
      return repo.fetchCourseEntryView(courseIdOrSlug);
    });

final courseEntryViewProvider =
    AutoDisposeFutureProvider.family<CourseEntryViewData, String>((
      ref,
      courseIdOrSlug,
    ) async {
      ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
      final repo = ref.watch(coursesRepositoryProvider);
      return repo.fetchCourseEntryView(courseIdOrSlug);
    });

final courseByIdProvider =
    AutoDisposeFutureProvider.family<CourseSummary?, String>((
      ref,
      courseId,
    ) async {
      final repo = ref.watch(coursesRepositoryProvider);
      return repo.getCourseById(courseId);
    });

final courseStateProvider =
    AutoDisposeFutureProvider.family<CourseAccessData?, String>((
      ref,
      courseId,
    ) async {
      final auth = ref.watch(authControllerProvider);
      if (!auth.isAuthenticated) {
        return null;
      }
      final repo = ref.watch(coursesRepositoryProvider);
      return repo.fetchCourseState(courseId);
    });

final lessonDetailProvider =
    AutoDisposeFutureProvider.family<LessonViewSurface, String>((
      ref,
      lessonId,
    ) async {
      final repo = ref.watch(coursesRepositoryProvider);
      return repo.fetchLessonDetail(lessonId);
    });

class EnrollController
    extends AutoDisposeFamilyAsyncNotifier<CourseAccessData?, String> {
  late final String _courseId;

  @override
  FutureOr<CourseAccessData?> build(String courseId) {
    _courseId = courseId;
    return null;
  }

  Future<void> enroll() async {
    final repo = ref.read(coursesRepositoryProvider);
    state = const AsyncLoading();
    try {
      final courseState = await repo.enrollCourse(_courseId);
      state = AsyncData(courseState);
    } catch (error, stackTrace) {
      state = AsyncError(AppFailure.from(error, stackTrace), stackTrace);
    }
  }
}

final enrollProvider =
    AutoDisposeAsyncNotifierProviderFamily<
      EnrollController,
      CourseAccessData?,
      String
    >(EnrollController.new);
