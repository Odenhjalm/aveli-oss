import 'package:flutter/painting.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/courses/application/course_providers.dart'
    as courses;
import 'package:aveli/features/classrooms/application/teacher_presence_assets_controller.dart'
    as teacher_presence_assets;
import 'package:aveli/features/home/application/home_audio_controller.dart'
    as home_audio;
import 'package:aveli/features/home/application/home_audio_session_controller.dart'
    as home_audio_session;
import 'package:aveli/features/home/application/home_entry_view_provider.dart'
    as home_entry;
import 'package:aveli/features/home/application/home_player_startup_metrics.dart'
    as home_metrics;
import 'package:aveli/features/studio/application/home_player_library_controller.dart'
    as home_player_library;
import 'package:aveli/features/studio/application/studio_providers.dart'
    as studio;
import 'package:aveli/features/studio/presentation/lesson_media_preview_cache.dart'
    as lesson_preview;
import 'package:aveli/features/teacher_identity/application/teacher_identity_providers.dart'
    as teacher_identity;
import 'package:aveli/features/teacher_operations/application/teacher_operations_providers.dart'
    as teacher_operations;

final identityIsolationBindingProvider = Provider<void>((ref) {
  ref.listen<AuthSessionScope>(authSessionScopeProvider, (previous, next) {
    if (previous == null || previous == next) {
      return;
    }
    _invalidateIdentityScopedState(ref);
  }, fireImmediately: false);
});

void _invalidateIdentityScopedState(Ref ref) {
  ref.invalidate(currentProfileProvider);
  ref.invalidate(home_entry.homeEntryViewProvider);
  ref.invalidate(home_audio.homeAudioProvider);
  ref.invalidate(home_audio_session.homeAudioSessionControllerProvider);
  ref.invalidate(home_metrics.homePlayerStartupMetricsProvider);
  ref.invalidate(home_player_library.homePlayerLibraryProvider);
  ref.invalidate(studio.studioCoursesProvider);
  ref.invalidate(studio.studioCourseFamiliesProvider);
  ref.invalidate(studio.myCoursesProvider);
  ref.invalidate(studio.studioStatusProvider);
  ref.invalidate(studio.teacherSpecialOfferExecutionProvider);
  ref.invalidate(studio.studioUploadQueueProvider);
  ref.invalidate(
    teacher_presence_assets.teacherPresenceAssetsControllerProvider,
  );
  ref.invalidate(lesson_preview.lessonMediaPreviewCacheProvider);
  ref.invalidate(teacher_identity.teacherIdentityEditorProvider);
  ref.invalidate(teacher_operations.teacherOperationsProvider);
  ref.invalidate(courses.myCoursesProvider);
  ref.invalidate(courses.introSelectionStateProvider);
  _clearFlutterImageCache();
}

void _clearFlutterImageCache() {
  try {
    final imageCache = PaintingBinding.instance.imageCache;
    imageCache.clear();
    imageCache.clearLiveImages();
  } catch (_) {
  }
}
