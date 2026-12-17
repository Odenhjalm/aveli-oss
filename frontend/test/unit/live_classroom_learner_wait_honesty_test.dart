import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/presentation/live_classroom_video_surfaces.dart';
import 'package:aveli/shared/media/rendering/live_video_renderer.dart';

void main() {
  group('the learner wait is bounded and honest', () {
    test('surface escalates to overdue once the wait outlives its bound', () {
      final waiting = learnerTeacherVideoSurfaceState<Object>(
        remoteTrack: null,
        remoteVideoMuted: false,
        teacherDisconnected: false,
        waitingForTeacher: true,
        unavailable: false,
      );
      expect(waiting, VideoSurfaceState.waiting);

      final overdue = learnerTeacherVideoSurfaceState<Object>(
        remoteTrack: null,
        remoteVideoMuted: false,
        teacherDisconnected: false,
        waitingForTeacher: true,
        unavailable: false,
        teacherVideoOverdue: true,
      );
      expect(overdue, VideoSurfaceState.overdue);
    });

    test('a dropped learner transport is not blamed on the teacher', () {
      final state = learnerTeacherVideoSurfaceState<Object>(
        remoteTrack: null,
        remoteVideoMuted: false,
        teacherDisconnected: false,
        waitingForTeacher: true,
        unavailable: false,
        transportInterrupted: true,
      );

      expect(state, VideoSurfaceState.reconnecting);
      expect(state, isNot(VideoSurfaceState.waiting));
    });

    test('the overdue copy is distinct from waiting, and still passive', () {
      final waiting = LearnerTeacherVideoContinuityPresentation.from(
        VideoSurfaceState.waiting,
      );
      final overdue = LearnerTeacherVideoContinuityPresentation.from(
        VideoSurfaceState.overdue,
      );
      final reconnecting = LearnerTeacherVideoContinuityPresentation.from(
        VideoSurfaceState.reconnecting,
      );

      expect(waiting.actionRequired, isFalse);
      expect(overdue.actionRequired, isFalse);
      expect(overdue.placeholderTitle, isNot(waiting.placeholderTitle));
      expect(reconnecting.placeholderTitle, isNot(waiting.placeholderTitle));
    });
  });

}
