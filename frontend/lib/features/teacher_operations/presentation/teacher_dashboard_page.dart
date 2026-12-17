import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_extras.dart';
import 'package:aveli/features/teacher_operations/application/teacher_operations_providers.dart';
import 'package:aveli/features/teacher_operations/data/teacher_operations_models.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/top_nav_action_buttons.dart';

class TeacherDashboardPage extends ConsumerWidget {
  const TeacherDashboardPage({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final projectionAsync = ref.watch(teacherOperationsProvider);
    return AppScaffold(
      title: 'Lärare',
      maxContentWidth: 980,
      logoSize: 0,
      showHomeAction: false,
      onBack: () => context.goNamed(AppRoute.home),
      actions: const [TopNavActionButtons()],
      body: projectionAsync.when(
        loading: () => const _TeacherDashboardLoading(),
        error: (error, stackTrace) => _TeacherDashboardError(error: error),
        data: (projection) {
          if (_isEmptyScope(projection)) {
            return _TeacherDashboardEmpty(projection: projection);
          }
          return _TeacherDashboardContent(projection: projection);
        },
      ),
    );
  }
}

bool _isEmptyScope(TeacherOperationsProjection projection) {
  return projection.courses.isEmpty &&
      projection.learners.isEmpty &&
      projection.attention.isEmpty;
}

class _TeacherDashboardLoading extends StatelessWidget {
  const _TeacherDashboardLoading();

  @override
  Widget build(BuildContext context) {
    return ListView(
      key: const ValueKey<String>('teacher-dashboard-loading'),
      padding: const EdgeInsets.fromLTRB(16, 24, 16, 48),
      children: const [
        Text('Laddar lärarvyn...'),
        SizedBox(height: 16),
        _SkeletonCard(height: 92),
        SizedBox(height: 16),
        _SkeletonCard(height: 168),
        SizedBox(height: 16),
        _SkeletonCard(height: 168),
      ],
    );
  }
}

class _SkeletonCard extends StatelessWidget {
  const _SkeletonCard({required this.height});

  final double height;

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      opacity: 0.12,
      borderColor: Colors.white.withValues(alpha: 0.14),
      child: SizedBox(
        height: height,
        child: const Center(child: CircularProgressIndicator(strokeWidth: 2)),
      ),
    );
  }
}

class _TeacherDashboardError extends ConsumerWidget {
  const _TeacherDashboardError({required this.error});

  final Object error;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final message = error is AppFailure
        ? (error as AppFailure).message
        : 'Lärarvyn kunde inte laddas.';
    return Center(
      key: const ValueKey<String>('teacher-dashboard-error'),
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: GlassCard(
          opacity: 0.16,
          borderColor: theme.colorScheme.error.withValues(alpha: 0.35),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(
                Icons.error_outline,
                color: theme.colorScheme.error,
                size: 42,
              ),
              const SizedBox(height: 12),
              Text(
                message,
                textAlign: TextAlign.center,
                style: theme.textTheme.bodyMedium,
              ),
              const SizedBox(height: 16),
              FilledButton.icon(
                onPressed: () => ref.invalidate(teacherOperationsProvider),
                icon: const Icon(Icons.refresh),
                label: const Text('Försök igen'),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _TeacherDashboardEmpty extends StatelessWidget {
  const _TeacherDashboardEmpty({required this.projection});

  final TeacherOperationsProjection projection;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return ListView(
      key: const ValueKey<String>('teacher-dashboard-empty'),
      padding: const EdgeInsets.fromLTRB(16, 24, 16, 48),
      children: [
        _DashboardHeader(projection: projection),
        const SizedBox(height: 16),
        GlassCard(
          opacity: 0.16,
          borderColor: Colors.white.withValues(alpha: 0.16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Icon(
                Icons.school_outlined,
                color: theme.colorScheme.primary,
                size: 40,
              ),
              const SizedBox(height: 12),
              Text(
                'Inga kurser i lärarvyn ännu.',
                style: theme.textTheme.titleMedium?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 8),
              Text(
                'När kurser och elever finns i projectionen visas de här.',
                style: theme.textTheme.bodyMedium,
              ),
            ],
          ),
        ),
      ],
    );
  }
}

class _TeacherDashboardContent extends StatelessWidget {
  const _TeacherDashboardContent({required this.projection});

  final TeacherOperationsProjection projection;

  @override
  Widget build(BuildContext context) {
    return ListView(
      key: const ValueKey<String>('teacher-dashboard-content'),
      padding: const EdgeInsets.fromLTRB(16, 24, 16, 48),
      children: [
        _DashboardHeader(projection: projection),
        const SizedBox(height: 16),
        _NeedsAttentionSection(projection: projection),
        const SizedBox(height: 16),
        _LearnersSection(learners: projection.learners),
        const SizedBox(height: 16),
        _CoursesSection(courses: projection.courses),
        const SizedBox(height: 16),
        _GlobalActionsSection(actions: projection.actions),
      ],
    );
  }
}

class _DashboardHeader extends StatelessWidget {
  const _DashboardHeader({required this.projection});

  final TeacherOperationsProjection projection;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return GlassCard(
      key: const ValueKey<String>('teacher-dashboard-header'),
      opacity: 0.14,
      borderColor: Colors.white.withValues(alpha: 0.14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Lärare',
            style: theme.textTheme.headlineSmall?.copyWith(
              fontWeight: FontWeight.w800,
            ),
          ),
          const SizedBox(height: 6),
          Text(
            _generatedAtLabel(projection.generatedAt),
            style: theme.textTheme.bodyMedium,
          ),
          const SizedBox(height: 12),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              _MetricChip(
                icon: Icons.menu_book_outlined,
                label: '${projection.courses.length} kurser',
              ),
              _MetricChip(
                icon: Icons.people_outline,
                label: '${projection.learners.length} elever',
              ),
              _MetricChip(
                icon: Icons.priority_high_outlined,
                label: '${projection.attention.length} signaler',
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _MetricChip extends StatelessWidget {
  const _MetricChip({required this.icon, required this.label});

  final IconData icon;
  final String label;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
      decoration: BoxDecoration(
        color: theme.colorScheme.surface.withValues(alpha: 0.68),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(
          color: theme.colorScheme.outline.withValues(alpha: 0.16),
        ),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 16),
          const SizedBox(width: 6),
          Text(label, style: theme.textTheme.labelMedium),
        ],
      ),
    );
  }
}

class _NeedsAttentionSection extends StatelessWidget {
  const _NeedsAttentionSection({required this.projection});

  final TeacherOperationsProjection projection;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final ordered = [...projection.attention]
      ..sort((a, b) {
        final severity = _severityRank(
          a.severity,
        ).compareTo(_severityRank(b.severity));
        if (severity != 0) return severity;
        return (a.attentionId ?? '').compareTo(b.attentionId ?? '');
      });

    return _Section(
      key: const ValueKey<String>('teacher-needs-attention'),
      title: 'Needs Attention',
      icon: Icons.notification_important_outlined,
      child: ordered.isEmpty
          ? Row(
              children: [
                Icon(
                  Icons.check_circle_outline,
                  color: theme.colorScheme.primary,
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    'Inga åtgärdssignaler just nu.',
                    style: theme.textTheme.bodyMedium,
                  ),
                ),
              ],
            )
          : Column(
              children: [
                for (final item in ordered)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 10),
                    child: _AttentionTile(
                      item: item,
                      learner: _learnerFor(projection.learners, item),
                      course: _courseFor(projection, item),
                    ),
                  ),
              ],
            ),
    );
  }
}

class _AttentionTile extends StatelessWidget {
  const _AttentionTile({
    required this.item,
    required this.learner,
    required this.course,
  });

  final TeacherAttentionItem item;
  final TeacherLearnerRow? learner;
  final TeacherCourseSummary? course;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final severity = item.severity ?? 'info';
    final learnerName = learner?.learner.displayName ?? 'Okänd elev';
    final courseTitle = course?.title ?? learner?.course.title ?? 'Okänd kurs';
    return Container(
      key: ValueKey<String>(
        'teacher-attention-${item.attentionId ?? item.code}',
      ),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: theme.colorScheme.surface.withValues(alpha: 0.62),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: _severityColor(theme, severity)),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(_severityIcon(severity), color: _severityColor(theme, severity)),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Wrap(
                  spacing: 8,
                  runSpacing: 6,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    _SeverityBadge(severity: severity),
                    Text(
                      _attentionLabel(item.code),
                      style: theme.textTheme.titleSmall?.copyWith(
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 4),
                Text(
                  '$learnerName · $courseTitle',
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.bodyMedium,
                ),
                if (item.retryAfter != null) ...[
                  const SizedBox(height: 4),
                  Text(
                    'Nästa upplåsning ${_compactDateTime(item.retryAfter)}',
                    style: theme.textTheme.bodySmall,
                  ),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _LearnersSection extends StatelessWidget {
  const _LearnersSection({required this.learners});

  final List<TeacherLearnerRow> learners;

  @override
  Widget build(BuildContext context) {
    return _Section(
      key: const ValueKey<String>('teacher-learners'),
      title: 'Learners',
      icon: Icons.people_outline,
      child: learners.isEmpty
          ? const Text('Inga elever i projectionen ännu.')
          : Column(
              children: [
                for (final learner in learners)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 10),
                    child: _LearnerRowTile(learner: learner),
                  ),
              ],
            ),
    );
  }
}

class _LearnerRowTile extends StatelessWidget {
  const _LearnerRowTile({required this.learner});

  final TeacherLearnerRow learner;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final severity = learner.attentionState.severity ?? 'none';
    final name = learner.learner.displayName ?? 'Okänd elev';
    final course = learner.course.title ?? 'Okänd kurs';
    final progress = learner.progress;
    final currentLesson = learner.currentLesson?.title;
    final percent = progress.percent.round();
    final detailAction = _learnerAction(learner.actions, 'open_learner_detail');
    final canOpenDetail = _canOpenLearnerDetail(detailAction);
    return InkWell(
      key: ValueKey<String>('teacher-learner-row-${learner.rowId ?? name}'),
      borderRadius: BorderRadius.circular(12),
      onTap: canOpenDetail
          ? () => _openLearnerDetail(context, detailAction!)
          : null,
      child: Container(
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(
          color: theme.colorScheme.surface.withValues(alpha: 0.62),
          borderRadius: BorderRadius.circular(12),
          border: Border.all(
            color: theme.colorScheme.outline.withValues(alpha: 0.14),
          ),
        ),
        child: Row(
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          '$name · $course',
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: theme.textTheme.titleSmall?.copyWith(
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      _SeverityBadge(severity: severity),
                    ],
                  ),
                  const SizedBox(height: 4),
                  Text(
                    _learnerProgressLabel(
                      percent: percent,
                      completed: progress.completedLessonCount,
                      total: progress.totalLessonCount,
                      state: progress.state,
                      currentLesson: currentLesson,
                    ),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: theme.textTheme.bodySmall,
                  ),
                ],
              ),
            ),
            const SizedBox(width: 8),
            Tooltip(
              message: canOpenDetail
                  ? 'Öppna elevdetalj'
                  : _disabledActionReason(detailAction),
              child: Icon(
                canOpenDetail ? Icons.chevron_right : Icons.lock_clock_outlined,
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _CoursesSection extends StatelessWidget {
  const _CoursesSection({required this.courses});

  final List<TeacherCourseSummary> courses;

  @override
  Widget build(BuildContext context) {
    return _Section(
      key: const ValueKey<String>('teacher-courses'),
      title: 'Courses',
      icon: Icons.menu_book_outlined,
      child: courses.isEmpty
          ? const Text('Inga kurser i scope.')
          : Column(
              children: [
                for (final course in courses)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 10),
                    child: _CourseSummaryTile(course: course),
                  ),
              ],
            ),
    );
  }
}

class _CourseSummaryTile extends StatelessWidget {
  const _CourseSummaryTile({required this.course});

  final TeacherCourseSummary course;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: theme.colorScheme.surface.withValues(alpha: 0.62),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(
          color: theme.colorScheme.outline.withValues(alpha: 0.14),
        ),
      ),
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  course.title ?? 'Okänd kurs',
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.titleSmall?.copyWith(
                    fontWeight: FontWeight.w700,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  '${course.learnerCount} elever · ${course.visibility ?? 'okänd'}',
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.bodySmall,
                ),
              ],
            ),
          ),
          const SizedBox(width: 8),
          if (course.dripAuthoring.scheduleLocked)
            const Tooltip(
              message: 'Schemat är låst efter första enrollment',
              child: Icon(Icons.lock_outline, size: 20),
            ),
        ],
      ),
    );
  }
}

class _GlobalActionsSection extends StatelessWidget {
  const _GlobalActionsSection({required this.actions});

  final List<TeacherProjectionAction> actions;

  @override
  Widget build(BuildContext context) {
    return _Section(
      key: const ValueKey<String>('teacher-global-actions'),
      title: 'Actions',
      icon: Icons.bolt_outlined,
      child: actions.isEmpty
          ? const Text('Inga globala actions i projectionen.')
          : Wrap(
              spacing: 10,
              runSpacing: 10,
              children: [
                for (final action in actions)
                  _ProjectionActionButton(action: action),
              ],
            ),
    );
  }
}

class _ProjectionActionButton extends StatelessWidget {
  const _ProjectionActionButton({required this.action});

  final TeacherProjectionAction action;

  @override
  Widget build(BuildContext context) {
    final label = _actionLabel(action.action);
    final enabled = _canRunPhaseOneAction(action);
    final reason = action.reason ?? 'kommer i nästa fas';
    return Tooltip(
      message: enabled ? label : reason,
      child: OutlinedButton.icon(
        key: ValueKey<String>('teacher-action-${action.action ?? 'unknown'}'),
        onPressed: enabled ? () => _runPhaseOneAction(context, action) : null,
        icon: Icon(_actionIcon(action.action)),
        label: Text(label),
      ),
    );
  }
}

class _Section extends StatelessWidget {
  const _Section({
    super.key,
    required this.title,
    required this.icon,
    required this.child,
  });

  final String title;
  final IconData icon;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return GlassCard(
      opacity: 0.14,
      borderColor: Colors.white.withValues(alpha: 0.14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(icon, size: 20),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  title,
                  style: theme.textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.w800,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          child,
        ],
      ),
    );
  }
}

class _SeverityBadge extends StatelessWidget {
  const _SeverityBadge({required this.severity});

  final String severity;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final color = _severityColor(theme, severity);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: color.withValues(alpha: 0.45)),
      ),
      child: Text(
        _severityLabel(severity),
        style: theme.textTheme.labelSmall?.copyWith(color: color),
      ),
    );
  }
}

TeacherLearnerRow? _learnerFor(
  List<TeacherLearnerRow> learners,
  TeacherAttentionItem item,
) {
  for (final learner in learners) {
    if (learner.learner.userId == item.learnerId &&
        learner.course.courseId == item.courseId) {
      return learner;
    }
  }
  return null;
}

TeacherCourseSummary? _courseFor(
  TeacherOperationsProjection projection,
  TeacherAttentionItem item,
) {
  for (final course in projection.courses) {
    if (course.courseId == item.courseId) return course;
  }
  return null;
}

int _severityRank(String? severity) {
  return switch (severity) {
    'blocked' => 0,
    'action_needed' => 1,
    'info' => 2,
    _ => 3,
  };
}

Color _severityColor(ThemeData theme, String severity) {
  return switch (severity) {
    'blocked' => theme.colorScheme.error,
    'action_needed' => Colors.amber.shade800,
    'info' => theme.colorScheme.primary,
    _ => theme.colorScheme.outline,
  };
}

IconData _severityIcon(String severity) {
  return switch (severity) {
    'blocked' => Icons.block_outlined,
    'action_needed' => Icons.priority_high_outlined,
    'info' => Icons.info_outline,
    _ => Icons.check_circle_outline,
  };
}

String _severityLabel(String severity) {
  return switch (severity) {
    'blocked' => 'Blockerad',
    'action_needed' => 'Åtgärd',
    'info' => 'Info',
    _ => 'OK',
  };
}

String _attentionLabel(String? code) {
  return switch (code) {
    'access_missing' => 'Saknar åtkomst',
    'course_access_denied' => 'Kursåtkomst nekad',
    'lesson_drip_locked' => 'Drip-låst lektion',
    'intro_selection_locked' => 'Introval låst',
    'course_family_progression_blocked' => 'Kursfamilj blockerad',
    'authoring_lock_risk' => 'Låst kursstruktur',
    _ => 'Signal',
  };
}

String _learnerProgressLabel({
  required int percent,
  required int completed,
  required int total,
  required String? state,
  required String? currentLesson,
}) {
  final parts = <String>[
    '$percent%',
    '$completed/$total lektioner',
    if (state != null) state,
    if (currentLesson != null) currentLesson,
  ];
  return parts.join(' · ');
}

TeacherProjectionAction? _learnerAction(
  List<TeacherProjectionAction> actions,
  String actionName,
) {
  for (final action in actions) {
    if (action.action == actionName) return action;
  }
  return null;
}

bool _canOpenLearnerDetail(TeacherProjectionAction? action) {
  return action != null &&
      action.enabled &&
      _stringTarget(action, 'learner_id') != null &&
      _stringTarget(action, 'course_id') != null;
}

void _openLearnerDetail(BuildContext context, TeacherProjectionAction action) {
  final learnerId = _stringTarget(action, 'learner_id');
  final courseId = _stringTarget(action, 'course_id');
  if (learnerId == null || courseId == null) return;
  context.goNamed(
    AppRoute.teacherLearnerDetail,
    pathParameters: {'learnerId': learnerId, 'courseId': courseId},
  );
}

String _disabledActionReason(TeacherProjectionAction? action) {
  if (action == null) return 'Elevdetalj saknas i projectionen';
  return action.reason ?? 'Elevdetalj är inte tillgänglig';
}

String _actionLabel(String? action) {
  return switch (action) {
    'create_invitation' => 'Skapa inbjudan',
    'create_direct_access_grant' => 'Ge tillgång',
    'open_course_in_studio' => 'Öppna kurs',
    'open_lesson_preview' => 'Förhandsvisa',
    'open_learner_detail' => 'Elevdetalj',
    _ => 'Action',
  };
}

IconData _actionIcon(String? action) {
  return switch (action) {
    'create_invitation' => Icons.mail_outline,
    'create_direct_access_grant' => Icons.key_outlined,
    'open_course_in_studio' => Icons.edit_outlined,
    'open_lesson_preview' => Icons.visibility_outlined,
    'open_learner_detail' => Icons.person_search_outlined,
    _ => Icons.bolt_outlined,
  };
}

bool _canRunPhaseOneAction(TeacherProjectionAction action) {
  return action.enabled &&
      action.action == 'open_course_in_studio' &&
      _stringTarget(action, 'course_id') != null;
}

void _runPhaseOneAction(BuildContext context, TeacherProjectionAction action) {
  if (action.action == 'open_course_in_studio') {
    context.goNamed(
      AppRoute.teacherEditor,
      extra: CourseEditorRouteArgs(
        courseId: _stringTarget(action, 'course_id'),
      ),
    );
  }
}

String? _stringTarget(TeacherProjectionAction action, String key) {
  final value = action.target[key];
  if (value == null) return null;
  final text = value.toString().trim();
  return text.isEmpty ? null : text;
}

String _generatedAtLabel(DateTime? value) {
  if (value == null) return 'Projection redo';
  return 'Projection genererad ${_compactDateTime(value)}';
}

String _compactDateTime(DateTime? value) {
  if (value == null) return '';
  final local = value.toLocal();
  final date = '${local.year}-${_two(local.month)}-${_two(local.day)}';
  final time = '${_two(local.hour)}:${_two(local.minute)}';
  return '$date $time';
}

String _two(int value) => value.toString().padLeft(2, '0');
