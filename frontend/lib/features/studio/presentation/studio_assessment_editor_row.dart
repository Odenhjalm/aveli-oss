import 'package:flutter/material.dart';
import 'package:aveli/features/assessments/presentation/assessment_button_style.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/routing/route_extras.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/courses/data/courses_repository.dart'
    show CourseSummary;
import 'package:aveli/features/studio/application/studio_assessment_providers.dart';
import 'package:aveli/features/studio/data/studio_assessment_models.dart';
import 'package:aveli/features/studio/presentation/studio_assessment_async.dart';
import 'package:aveli/shared/widgets/glass_card.dart';

class StudioAssessmentEditorRow extends ConsumerWidget {
  const StudioAssessmentEditorRow({
    super.key,
    required this.courseId,
    required this.familyTeacherId,
    required this.currentUserId,
    this.courseTitle,
    this.requiredEnrollmentSource,
  });

  final String courseId;
  final String familyTeacherId;
  final String currentUserId;
  final String? courseTitle;

  final String? requiredEnrollmentSource;

  void _invalidate(WidgetRef ref) {
    ref.invalidate(studioCourseAssessmentsProvider(courseId));
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    if (familyTeacherId != currentUserId ||
        requiredEnrollmentSource ==
            CourseSummary.introRequiredEnrollmentSource) {
      return const SizedBox.shrink(
        key: ValueKey<String>('assessment-section-absent'),
      );
    }
    final state = ref.watch(studioCourseAssessmentsProvider(courseId));
    final payload = state.valueOrNull;
    if (state.hasError || payload == null) {
      return StudioAsyncState(
        loading: state.isLoading,
        error: state.error,
        onRetry: () => _invalidate(ref),
      );
    }
    if (payload.text.isEmpty) {
      return StudioAsyncState(loading: false, onRetry: () => _invalidate(ref));
    }
    if (payload.family?.isIntroCourse ?? false) {
      return const SizedBox.shrink(
        key: ValueKey<String>('assessment-section-absent'),
      );
    }
    final text = payload.text;
    final t = Theme.of(context).textTheme;
    return GlassCard(
      key: const ValueKey<String>('assessment-section'),
      padding: const EdgeInsets.all(16),
      borderRadius: BorderRadius.circular(20),
      opacity: 1,
      borderColor: Colors.white.withValues(alpha: 0.35),
      child: Wrap(
        crossAxisAlignment: WrapCrossAlignment.center,
        alignment: WrapAlignment.spaceBetween,
        spacing: 12,
        runSpacing: 8,
        children: [
          Text(
            key: const ValueKey<String>('assessment-bank-status'),
            payload.presentation.text('bank_status'),
            style: t.bodyMedium,
          ),
          FilledButton.icon(
            style: assessmentFilledButtonStyle(),
            key: const ValueKey<String>('assessment-window-open'),
            onPressed: () => context.push(
              RoutePath.diplomaWorkspace(
                familyId: payload.courseFamilyId,
                courseId: courseId,
                area: 'steg',
              ),
              extra: StudioAssessmentWindowRouteArgs(courseTitle: courseTitle),
            ),
            icon: const Icon(Icons.quiz_outlined),
            label: Text(
              text.has('assessment.studio.workspace.title')
                  ? text.text('assessment.studio.workspace.title')
                  : text.text(StudioAssessmentTextIds.sectionTitle),
            ),
          ),
        ],
      ),
    );
  }
}
