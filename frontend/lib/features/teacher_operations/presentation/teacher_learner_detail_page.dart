import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/features/teacher_operations/application/teacher_operations_providers.dart';
import 'package:aveli/features/teacher_operations/data/teacher_operations_models.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/top_nav_action_buttons.dart';

class TeacherLearnerDetailPage extends ConsumerWidget {
  const TeacherLearnerDetailPage({super.key, required this.keyData});

  final TeacherLearnerDetailKey keyData;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final normalized = keyData.normalized;
    if (normalized.learnerId.isEmpty || normalized.courseId.isEmpty) {
      return const _TeacherLearnerDetailScaffold(
        body: _TeacherLearnerDetailLocalError(),
      );
    }

    final detailAsync = ref.watch(teacherLearnerDetailProvider(normalized));
    return _TeacherLearnerDetailScaffold(
      body: detailAsync.when(
        loading: () => const _TeacherLearnerDetailLoading(),
        error: (error, stackTrace) => _TeacherLearnerDetailError(
          error: error,
          onRetry: () =>
              ref.invalidate(teacherLearnerDetailProvider(normalized)),
        ),
        data: (detail) => _TeacherLearnerDetailContent(detail: detail),
      ),
    );
  }
}

class _TeacherLearnerDetailScaffold extends StatelessWidget {
  const _TeacherLearnerDetailScaffold({required this.body});

  final Widget body;

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      title: 'Elevdetalj',
      maxContentWidth: 980,
      logoSize: 0,
      showHomeAction: false,
      onBack: () => context.goNamed(AppRoute.teacherHome),
      actions: const [TopNavActionButtons()],
      body: body,
    );
  }
}

class _TeacherLearnerDetailLoading extends StatelessWidget {
  const _TeacherLearnerDetailLoading();

  @override
  Widget build(BuildContext context) {
    return ListView(
      key: const ValueKey<String>('teacher-learner-detail-loading'),
      padding: const EdgeInsets.fromLTRB(16, 24, 16, 48),
      children: const [
        _SkeletonCard(height: 136),
        SizedBox(height: 16),
        _SkeletonCard(height: 168),
        SizedBox(height: 16),
        _SkeletonCard(height: 220),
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

class _TeacherLearnerDetailError extends StatelessWidget {
  const _TeacherLearnerDetailError({
    required this.error,
    required this.onRetry,
  });

  final Object error;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final message = error is AppFailure
        ? (error as AppFailure).message
        : 'Elevdetaljen kunde inte laddas.';
    return Center(
      key: const ValueKey<String>('teacher-learner-detail-error'),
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
                onPressed: onRetry,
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

class _TeacherLearnerDetailLocalError extends StatelessWidget {
  const _TeacherLearnerDetailLocalError();

  @override
  Widget build(BuildContext context) {
    return const Center(
      key: ValueKey<String>('teacher-learner-detail-local-error'),
      child: Padding(
        padding: EdgeInsets.all(24),
        child: GlassCard(
          opacity: 0.16,
          child: Text('Elevdetaljen saknar learnerId eller courseId.'),
        ),
      ),
    );
  }
}

class _TeacherLearnerDetailContent extends StatelessWidget {
  const _TeacherLearnerDetailContent({required this.detail});

  final TeacherLearnerDetailProjection detail;

  @override
  Widget build(BuildContext context) {
    return ListView(
      key: const ValueKey<String>('teacher-learner-detail-content'),
      padding: const EdgeInsets.fromLTRB(16, 24, 16, 48),
      children: [
        _DetailHeader(detail: detail),
        const SizedBox(height: 16),
        _AccessProgressChips(detail: detail),
        const SizedBox(height: 16),
        _DetailPrimaryActions(actions: detail.actions),
        const SizedBox(height: 16),
        _DetailAttentionSection(attention: detail.attention),
        const SizedBox(height: 16),
        _DetailProgressSection(detail: detail),
        const SizedBox(height: 16),
        _CourseFamilyNextStepSection(nextStep: detail.courseFamilyNextStep),
        const SizedBox(height: 16),
        _LessonTimelineSection(timeline: detail.lessonTimeline),
        const SizedBox(height: 16),
        _DetailSecondaryActions(actions: detail.actions),
        const SizedBox(height: 16),
        _DetailProvenanceSection(sources: detail.sources),
      ],
    );
  }
}

class _DetailHeader extends StatelessWidget {
  const _DetailHeader({required this.detail});

  final TeacherLearnerDetailProjection detail;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final learnerName = detail.learner.displayName ?? 'Okänd elev';
    final courseTitle = detail.course.title ?? 'Okänd kurs';
    final currentLesson = _currentLesson(detail.lessonTimeline);
    return GlassCard(
      key: const ValueKey<String>('teacher-learner-detail-header'),
      opacity: 0.14,
      borderColor: Colors.white.withValues(alpha: 0.14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            learnerName,
            style: theme.textTheme.headlineSmall?.copyWith(
              fontWeight: FontWeight.w800,
            ),
          ),
          const SizedBox(height: 6),
          Text(courseTitle, style: theme.textTheme.titleMedium),
          if (currentLesson != null) ...[
            const SizedBox(height: 10),
            Text(
              'Aktuell lektion: ${currentLesson.title ?? 'okänd'}',
              style: theme.textTheme.bodyMedium,
            ),
          ],
        ],
      ),
    );
  }
}

class _AccessProgressChips extends StatelessWidget {
  const _AccessProgressChips({required this.detail});

  final TeacherLearnerDetailProjection detail;

  @override
  Widget build(BuildContext context) {
    final progress = detail.progressSummary;
    return Wrap(
      key: const ValueKey<String>('teacher-learner-detail-chips'),
      spacing: 8,
      runSpacing: 8,
      children: [
        _InfoChip(
          icon: detail.courseAccess.canAccess
              ? Icons.lock_open_outlined
              : Icons.lock_outline,
          label: detail.courseAccess.canAccess
              ? 'Åtkomst OK'
              : 'Saknar åtkomst',
        ),
        _InfoChip(
          icon: Icons.waterfall_chart_outlined,
          label: detail.courseAccess.isInDrip ? 'Drip aktiv' : 'Ej i drip',
        ),
        _InfoChip(
          icon: Icons.percent_outlined,
          label: '${progress.percent.round()}% · ${progress.state ?? 'okänd'}',
        ),
      ],
    );
  }
}

class _InfoChip extends StatelessWidget {
  const _InfoChip({required this.icon, required this.label});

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
      child: FittedBox(
        fit: BoxFit.scaleDown,
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 16),
            const SizedBox(width: 6),
            Text(label, style: theme.textTheme.labelMedium),
          ],
        ),
      ),
    );
  }
}

class _DetailPrimaryActions extends StatelessWidget {
  const _DetailPrimaryActions({required this.actions});

  final List<TeacherProjectionAction> actions;

  @override
  Widget build(BuildContext context) {
    final primary = actions
        .where(
          (action) =>
              action.action == 'open_lesson_preview' ||
              action.action == 'open_course_in_studio',
        )
        .toList(growable: false);
    return _ActionSection(
      key: const ValueKey<String>('teacher-learner-detail-primary-actions'),
      title: 'Primära actions',
      actions: primary,
    );
  }
}

class _DetailAttentionSection extends StatelessWidget {
  const _DetailAttentionSection({required this.attention});

  final List<TeacherAttentionItem> attention;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final ordered = [...attention]
      ..sort((a, b) {
        final severity = _severityRank(
          a.severity,
        ).compareTo(_severityRank(b.severity));
        if (severity != 0) return severity;
        return (a.attentionId ?? '').compareTo(b.attentionId ?? '');
      });
    return _Section(
      key: const ValueKey<String>('teacher-learner-detail-attention'),
      title: 'Attention',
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
                    'Inga åtgärdssignaler för eleven.',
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
                    child: _AttentionDetailTile(item: item),
                  ),
              ],
            ),
    );
  }
}

class _AttentionDetailTile extends StatelessWidget {
  const _AttentionDetailTile({required this.item});

  final TeacherAttentionItem item;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final severity = item.severity ?? 'info';
    return Container(
      key: ValueKey<String>(
        'teacher-detail-attention-${item.attentionId ?? item.code}',
      ),
      decoration: BoxDecoration(
        color: theme.colorScheme.surface.withValues(alpha: 0.62),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: _severityColor(theme, severity)),
      ),
      child: ExpansionTile(
        initiallyExpanded: false,
        leading: Icon(
          _severityIcon(severity),
          color: _severityColor(theme, severity),
        ),
        title: Text(_attentionLabel(item.code)),
        subtitle: Text(item.reasonCode ?? 'reason saknas'),
        children: [
          if (item.retryAfter != null)
            _DetailKeyValue(
              label: 'Nästa försök',
              value: _compactDateTime(item.retryAfter),
            ),
          if (item.evidence.isNotEmpty)
            _MapDetails(title: 'Evidence', values: item.evidence),
          if (item.allowedActions.isNotEmpty)
            _ActionWrap(actions: item.allowedActions),
        ],
      ),
    );
  }
}

class _DetailProgressSection extends StatelessWidget {
  const _DetailProgressSection({required this.detail});

  final TeacherLearnerDetailProjection detail;

  @override
  Widget build(BuildContext context) {
    final progress = detail.progressSummary;
    final continueLearning = detail.continueLearning;
    final latestCompletion = detail.latestCompletion;
    final continueTargetTitle = _lessonTitle(
      detail.lessonTimeline,
      continueLearning?.target?.lessonId,
    );
    final latestTitle = _lessonTitle(
      detail.lessonTimeline,
      latestCompletion?.lessonId,
    );
    return _Section(
      key: const ValueKey<String>('teacher-learner-detail-progress'),
      title: 'Progress',
      icon: Icons.trending_up_outlined,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _DetailKeyValue(
            label: 'Lektioner',
            value:
                '${progress.completedLessonCount}/${progress.totalLessonCount}',
          ),
          _DetailKeyValue(
            label: 'Tillgängliga',
            value: '${progress.availableLessonCount}',
          ),
          _DetailKeyValue(label: 'State', value: progress.state ?? 'okänd'),
          if (progress.lastActivityAt != null)
            _DetailKeyValue(
              label: 'Senaste aktivitet',
              value: _compactDateTime(progress.lastActivityAt),
            ),
          const Divider(height: 24),
          _DetailKeyValue(
            label: 'Continue learning',
            value: continueLearning?.status ?? 'saknas',
          ),
          if (continueTargetTitle != null)
            _DetailKeyValue(label: 'Mål', value: continueTargetTitle),
          if (continueLearning?.lastOpenedAt != null)
            _DetailKeyValue(
              label: 'Senast öppnad',
              value: _compactDateTime(continueLearning?.lastOpenedAt),
            ),
          if (continueLearning?.updateSource != null)
            _DetailKeyValue(
              label: 'Uppdaterad av',
              value: continueLearning!.updateSource!,
            ),
          if (latestCompletion != null) ...[
            const Divider(height: 24),
            _DetailKeyValue(
              label: 'Senaste completion',
              value: latestTitle ?? latestCompletion.lessonId ?? 'okänd',
            ),
            if (latestCompletion.completedAt != null)
              _DetailKeyValue(
                label: 'Slutförd',
                value: _compactDateTime(latestCompletion.completedAt),
              ),
            if (latestCompletion.completionSource != null)
              _DetailKeyValue(
                label: 'Källa',
                value: latestCompletion.completionSource!,
              ),
          ],
        ],
      ),
    );
  }
}

class _CourseFamilyNextStepSection extends StatelessWidget {
  const _CourseFamilyNextStepSection({required this.nextStep});

  final TeacherCourseFamilyNextStep? nextStep;

  @override
  Widget build(BuildContext context) {
    final step = nextStep;
    if (step == null || step.isEmpty) return const SizedBox.shrink();
    final blockedCode = _stringFromMap(step.blockedReason, 'code');
    return _Section(
      key: const ValueKey<String>('teacher-learner-detail-next-step'),
      title: 'Course-family next step',
      icon: Icons.route_outlined,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _DetailKeyValue(label: 'Outcome', value: step.outcome ?? 'okänd'),
          _DetailKeyValue(
            label: 'Reason',
            value: step.reasonCode ?? blockedCode ?? 'saknas',
          ),
          if (step.targetCourseId != null)
            _DetailKeyValue(
              label: 'Target course',
              value: step.targetCourseId!,
            ),
          if (step.targetLessonId != null)
            _DetailKeyValue(
              label: 'Target lesson',
              value: step.targetLessonId!,
            ),
          if (step.evidence.isNotEmpty)
            _MapDetails(title: 'Evidence', values: step.evidence),
        ],
      ),
    );
  }
}

class _LessonTimelineSection extends StatelessWidget {
  const _LessonTimelineSection({required this.timeline});

  final List<TeacherLessonTimelineItem> timeline;

  @override
  Widget build(BuildContext context) {
    return _Section(
      key: const ValueKey<String>('teacher-learner-detail-timeline'),
      title: 'Lesson timeline',
      icon: Icons.format_list_numbered_outlined,
      child: ExpansionTile(
        key: const ValueKey<String>('teacher-lesson-timeline-expansion'),
        initiallyExpanded: false,
        tilePadding: EdgeInsets.zero,
        title: Text('${timeline.length} lektioner'),
        children: [
          if (timeline.isEmpty)
            const Padding(
              padding: EdgeInsets.only(bottom: 8),
              child: Text('Ingen timeline i projectionen.'),
            )
          else
            for (final item in timeline) _LessonTimelineTile(item: item),
        ],
      ),
    );
  }
}

class _LessonTimelineTile extends StatelessWidget {
  const _LessonTimelineTile({required this.item});

  final TeacherLessonTimelineItem item;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return ListTile(
      dense: true,
      contentPadding: EdgeInsets.zero,
      leading: CircleAvatar(
        radius: 16,
        backgroundColor: theme.colorScheme.primary.withValues(alpha: 0.12),
        child: Text('${item.position}', style: theme.textTheme.labelSmall),
      ),
      title: Text(item.title ?? 'Okänd lektion'),
      subtitle: Text(
        [
          if (item.availability != null) item.availability,
          if (item.progression != null) item.progression,
          if (item.completedAt != null) _compactDateTime(item.completedAt),
        ].join(' · '),
      ),
    );
  }
}

class _DetailSecondaryActions extends StatelessWidget {
  const _DetailSecondaryActions({required this.actions});

  final List<TeacherProjectionAction> actions;

  @override
  Widget build(BuildContext context) {
    final secondary = actions
        .where(
          (action) =>
              action.action != 'open_lesson_preview' &&
              action.action != 'open_course_in_studio' &&
              action.action != 'open_learner_detail',
        )
        .toList(growable: false);
    return _ActionSection(
      key: const ValueKey<String>('teacher-learner-detail-secondary-actions'),
      title: 'Secondary actions',
      actions: secondary,
    );
  }
}

class _DetailProvenanceSection extends StatelessWidget {
  const _DetailProvenanceSection({required this.sources});

  final List<SourceProvenance> sources;

  @override
  Widget build(BuildContext context) {
    return _Section(
      key: const ValueKey<String>('teacher-learner-detail-provenance'),
      title: 'Datakälla',
      icon: Icons.source_outlined,
      child: ExpansionTile(
        key: const ValueKey<String>('teacher-detail-provenance-expansion'),
        initiallyExpanded: false,
        tilePadding: EdgeInsets.zero,
        title: Text('${sources.length} källor'),
        children: [
          for (final source in sources)
            ListTile(
              dense: true,
              contentPadding: EdgeInsets.zero,
              title: Text(source.source ?? 'okänd källa'),
              subtitle: Text(
                [
                  if (source.authority != null) source.authority,
                  if (source.note != null) source.note,
                ].join(' · '),
              ),
            ),
        ],
      ),
    );
  }
}

class _ActionSection extends StatelessWidget {
  const _ActionSection({super.key, required this.title, required this.actions});

  final String title;
  final List<TeacherProjectionAction> actions;

  @override
  Widget build(BuildContext context) {
    return _Section(
      title: title,
      icon: Icons.bolt_outlined,
      child: actions.isEmpty
          ? const Text('Inga actions i projectionen.')
          : _ActionWrap(actions: actions),
    );
  }
}

class _ActionWrap extends StatelessWidget {
  const _ActionWrap({required this.actions});

  final List<TeacherProjectionAction> actions;

  @override
  Widget build(BuildContext context) {
    return Wrap(
      spacing: 10,
      runSpacing: 10,
      children: [
        for (final action in actions)
          Tooltip(
            message:
                action.authorityNote ??
                action.reason ??
                _actionLabel(action.action),
            child: OutlinedButton.icon(
              key: ValueKey<String>(
                'teacher-detail-action-${action.action ?? 'unknown'}',
              ),
              onPressed: null,
              icon: Icon(_actionIcon(action.action)),
              label: Text(_actionLabel(action.action)),
            ),
          ),
      ],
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

class _DetailKeyValue extends StatelessWidget {
  const _DetailKeyValue({required this.label, required this.value});

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 132,
            child: Text(label, style: theme.textTheme.labelMedium),
          ),
          Expanded(child: Text(value, style: theme.textTheme.bodyMedium)),
        ],
      ),
    );
  }
}

class _MapDetails extends StatelessWidget {
  const _MapDetails({required this.title, required this.values});

  final String title;
  final Map<String, Object?> values;

  @override
  Widget build(BuildContext context) {
    return ExpansionTile(
      initiallyExpanded: false,
      tilePadding: EdgeInsets.zero,
      title: Text(title),
      children: [
        for (final entry in values.entries)
          _DetailKeyValue(label: entry.key, value: '${entry.value}'),
      ],
    );
  }
}

TeacherLessonTimelineItem? _currentLesson(
  List<TeacherLessonTimelineItem> timeline,
) {
  for (final item in timeline) {
    if (item.progression == 'current') return item;
  }
  return null;
}

String? _lessonTitle(
  List<TeacherLessonTimelineItem> timeline,
  String? lessonId,
) {
  if (lessonId == null) return null;
  for (final item in timeline) {
    if (item.lessonId == lessonId) return item.title;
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

String? _stringFromMap(Map<String, Object?> map, String key) {
  final value = map[key];
  if (value == null) return null;
  final text = value.toString().trim();
  return text.isEmpty ? null : text;
}

String _compactDateTime(DateTime? value) {
  if (value == null) return '';
  final local = value.toLocal();
  final date = '${local.year}-${_two(local.month)}-${_two(local.day)}';
  final time = '${_two(local.hour)}:${_two(local.minute)}';
  return '$date $time';
}

String _two(int value) => value.toString().padLeft(2, '0');
