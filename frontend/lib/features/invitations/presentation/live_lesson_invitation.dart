import 'package:aveli/features/classrooms/data/classroom_invitation.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

class InvitedLesson {
  const InvitedLesson(this.id, this.title, this.startsAt, this.classroomId);
  final String id;
  final String classroomId;
  final String title;
  final DateTime startsAt;

  String time(BuildContext context) {
    final local = startsAt.toLocal();
    final labels = MaterialLocalizations.of(context);
    return '${labels.formatMediumDate(local)} · ${labels.formatTimeOfDay(TimeOfDay.fromDateTime(local), alwaysUse24HourFormat: true)}';
  }
}

final invitedLessonsProvider = FutureProvider.autoDispose<List<InvitedLesson>>((
  ref,
) {
  final session = ref.watch(
    authControllerProvider.select(
      (state) => (
        hasToken: state.hasStoredToken,
        id: state.sessionUserId,
        generation: state.sessionGeneration,
      ),
    ),
  );
  if (!session.hasToken) return const <InvitedLesson>[];
  return ref
      .watch(apiClientProvider)
      .get(
        '/classrooms/live-invitations/mine',
        parser: (data) => [
          for (final row in data['invitations'] as List)
            InvitedLesson(
              row['gathering_id'] as String,
              row['title'] as String,
              DateTime.parse(row['scheduled_start_at'] as String),
              row['classroom_id'] as String,
            ),
        ],
      );
});

class InvitedLessonCards extends ConsumerWidget {
  const InvitedLessonCards({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final lessons =
        ref.watch(invitedLessonsProvider).asData?.value ??
        const <InvitedLesson>[];
    return Column(
      children: [
        for (final lesson in lessons)
          Card(
            child: ListTile(
              leading: const Icon(Icons.videocam_outlined),
              title: Text(lesson.title),
              subtitle: Text(
                'Inbjudan till livelektion · ${lesson.time(context)}',
              ),
              onTap: () => context.go(
                invitedClassroomLocation(lesson.classroomId, lesson.id),
              ),
            ),
          ),
      ],
    );
  }
}

class InvitedLessonPage extends ConsumerStatefulWidget {
  const InvitedLessonPage({super.key, required this.id});
  final String id;

  @override
  ConsumerState<InvitedLessonPage> createState() => _InvitedLessonPageState();
}

class _InvitedLessonPageState extends ConsumerState<InvitedLessonPage> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && !ref.read(invitedLessonsProvider).isLoading) {
        ref.invalidate(invitedLessonsProvider);
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final lessons = ref.watch(invitedLessonsProvider);
    return Scaffold(
      body: Center(
        child: lessons.when(
          loading: () => const CircularProgressIndicator(),
          error: (_, _) => TextButton(
            onPressed: () => ref.invalidate(invitedLessonsProvider),
            child: const Text('Hämta inbjudan igen'),
          ),
          data: (items) {
            final lesson = items.where((item) => item.id == widget.id).firstOrNull;
            if (lesson == null) {
              return const Text('Inbjudan gäller inte längre.');
            }
            WidgetsBinding.instance.addPostFrameCallback((_) {
              if (context.mounted &&
                  ModalRoute.of(context)?.isCurrent == true) {
                context.go(invitedClassroomLocation(lesson.classroomId, widget.id));
              }
            });
            return const CircularProgressIndicator();
          },
        ),
      ),
    );
  }
}
