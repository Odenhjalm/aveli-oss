import 'dart:async';

import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/features/classrooms/application/classroom_entry_view_provider.dart';
import 'package:aveli/features/classrooms/application/live_classroom_learner_subscribe_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_reconnect_session_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_teacher_publish_controller.dart';

class TeacherLiveClassroomRuntimeHost extends ConsumerWidget {
  const TeacherLiveClassroomRuntimeHost({
    super.key,
    required this.classroomId,
    required this.child,
  });

  final String classroomId;
  final Widget child;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final enabled = ref.watch(liveClassroomTeacherPublishFeatureFlagProvider);
    if (enabled) {
      final reconnectProvider =
          liveClassroomTeacherReconnectSessionControllerProvider(classroomId);
      ref.listen<LiveClassroomReconnectSessionState>(reconnectProvider, (
        previous,
        next,
      ) {
        if (next.phase == LiveClassroomReconnectPhase.restored &&
            previous?.phase != LiveClassroomReconnectPhase.restored) {
          unawaited(
            ref
                .read(
                  classroomStateDeliveryControllerProvider(
                    classroomId,
                  ).notifier,
                )
                .reconcileAfterTransportReconnect(),
          );
        }
      });
      ref.watch(reconnectProvider);
    }
    return child;
  }
}

class LearnerLiveClassroomRuntimeHost extends ConsumerWidget {
  const LearnerLiveClassroomRuntimeHost({
    super.key,
    required this.classroomId,
    required this.child,
  });

  final String classroomId;
  final Widget child;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final enabled = ref.watch(liveClassroomLearnerSubscribeFeatureFlagProvider);
    if (enabled) {
      final reconnectProvider =
          liveClassroomLearnerReconnectSessionControllerProvider(classroomId);
      ref.listen<LiveClassroomReconnectSessionState>(reconnectProvider, (
        previous,
        next,
      ) {
        if (next.phase == LiveClassroomReconnectPhase.restored &&
            previous?.phase != LiveClassroomReconnectPhase.restored) {
          unawaited(
            ref
                .read(
                  classroomStateDeliveryControllerProvider(
                    classroomId,
                  ).notifier,
                )
                .reconcileAfterTransportReconnect(),
          );
        }
      });
      ref.watch(reconnectProvider);
    }
    return child;
  }
}
