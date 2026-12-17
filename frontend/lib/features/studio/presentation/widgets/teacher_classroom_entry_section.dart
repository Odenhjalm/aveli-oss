import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/features/studio/application/studio_providers.dart';
import 'package:aveli/features/studio/application/teacher_course_family_operational_index_freshness.dart';
import 'package:aveli/features/studio/application/teacher_course_family_operational_index_provider.dart';
import 'package:aveli/features/studio/data/teacher_course_family_operational_index.dart';
import 'package:aveli/features/studio/observability/teacher_course_family_operational_index_observability.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';

const _teacherClassroomEntryKey = ValueKey<String>(
  'teacher-classroom-entry-section',
);
const _teacherClassroomEntryListKey = ValueKey<String>(
  'teacher-classroom-entry-list',
);
const _teacherClassroomEntryGridKey = ValueKey<String>(
  'teacher-classroom-entry-grid',
);

class TeacherClassroomEntrySection extends ConsumerStatefulWidget {
  const TeacherClassroomEntrySection({super.key});

  @override
  ConsumerState<TeacherClassroomEntrySection> createState() =>
      _TeacherClassroomEntrySectionState();
}

class _TeacherClassroomEntrySectionState
    extends ConsumerState<TeacherClassroomEntrySection> {
  String? _activatingCourseFamilyId;
  late final TeacherCourseFamilyOperationalIndexObservabilityContext
  _observability;

  @override
  void initState() {
    super.initState();
    _observability = ref.read(
      teacherCourseFamilyOperationalIndexObservabilityContextProvider,
    );
    _observability.featureMountStarted();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _observability.featureMountCompleted();
    });
  }

  @override
  void dispose() {
    _observability.featureDisposed();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    ref.watch(teacherCourseFamilyOperationalIndexObservabilityContextProvider);
    final theme = Theme.of(context);
    final operationalIndexAsync = ref.watch(
      teacherCourseFamilyOperationalIndexProvider,
    );
    _observePresentation(operationalIndexAsync);
    return Semantics(
      container: true,
      explicitChildNodes: true,
      identifier: 'teacher-course-family-operational-index',
      label: 'Klassrum',
      child: FocusTraversalGroup(
        policy: ReadingOrderTraversalPolicy(),
        child: GlassCard(
          key: _teacherClassroomEntryKey,
          padding: const EdgeInsets.all(24),
          opacity: 0.16,
          borderColor: Colors.white.withValues(alpha: 0.15),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          'Klassrum',
                          style: theme.textTheme.titleLarge?.copyWith(
                            fontWeight: FontWeight.w800,
                          ),
                        ),
                        const SizedBox(height: 8),
                        Text(
                          'Led varje kursfamiljs aktiva klassrum från en egen läraryta.',
                          style: theme.textTheme.bodyMedium?.copyWith(
                            height: 1.5,
                          ),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 14),
                  if (operationalIndexAsync.isRefreshing)
                    const SizedBox.square(
                      dimension: 24,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  else
                    IconButton(
                      key: const ValueKey<String>(
                        'teacher-classroom-entry-refresh',
                      ),
                      onPressed: _refreshOperationalIndex,
                      tooltip: 'Uppdatera klassrum',
                      icon: Icon(
                        Icons.refresh,
                        color: theme.colorScheme.primary,
                      ),
                    ),
                  const SizedBox(width: 4),
                  Icon(
                    Icons.school_outlined,
                    color: theme.colorScheme.primary,
                    size: 26,
                  ),
                ],
              ),
              const SizedBox(height: 20),
              operationalIndexAsync.when(
                loading: () => const _TeacherClassroomEntryLoading(),
                error: (error, stackTrace) => _TeacherClassroomEntryError(
                  message: 'Klassrummen kunde inte laddas.',
                  onRetry: _refreshOperationalIndex,
                ),
                data: (index) => _TeacherClassroomEntries(
                  items: index.items,
                  activatingCourseFamilyId: _activatingCourseFamilyId,
                  onOpen: _openTeacherClassroom,
                  onActivate: _activateClassroom,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  void _refreshOperationalIndex() {
    ref.read(teacherCourseFamilyOperationalIndexFreshnessProvider).refresh();
  }

  void _openTeacherClassroom(OpenTeacherClassroomAction action) {
    _observeAction('open_classroom');
    context.goNamed(
      AppRoute.teacherClassroom,
      pathParameters: <String, String>{'classroomId': action.classroomId},
    );
  }

  Future<void> _activateClassroom(ActivateTeacherClassroomAction action) async {
    if (_activatingCourseFamilyId != null) {
      return;
    }
    _observeAction('activate_classroom');
    setState(() {
      _activatingCourseFamilyId = action.courseFamilyId;
    });
    try {
      final result = await ref
          .read(studioRepositoryProvider)
          .activateCourseFamilyClassroom(courseFamilyId: action.courseFamilyId);
      ref
          .read(teacherCourseFamilyOperationalIndexFreshnessProvider)
          .markStale(
            TeacherCourseFamilyOperationalIndexFreshnessCause.classroomChanged,
          );
      if (!mounted) {
        return;
      }
      context.goNamed(
        AppRoute.teacherClassroom,
        pathParameters: <String, String>{
          'classroomId': result.classroom.classroomId,
        },
      );
    } catch (error) {
      _observability.emitBoundary(
        eventName: 'tcrm.presentation_action_completed',
        boundaryId: 'action_dispatch',
        stage: 'action_dispatch',
        owner: 'teacher_classroom_entry_section',
        result: 'failed',
        outcome: 'failed',
        data: const <String, Object?>{
          'action_type': 'activate_classroom',
          'failure_class': 'activation_failure',
        },
      );
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Klassrummet kunde inte aktiveras.')),
      );
    } finally {
      if (mounted) {
        setState(() {
          _activatingCourseFamilyId = null;
        });
      }
    }
  }

  void _observeAction(String actionType) {
    _observability.emitBoundary(
      eventName: 'tcrm.presentation_action_dispatched',
      boundaryId: 'action_dispatch',
      stage: 'action_dispatch',
      owner: 'teacher_classroom_entry_section',
      result: 'dispatched',
      outcome: 'start',
      data: <String, Object?>{'action_type': actionType},
    );
  }

  void _observePresentation(
    AsyncValue<TeacherCourseFamilyOperationalIndexPayload> value,
  ) {
    final generation = _observability.requestGeneration;
    value.when(
      loading: () {
        _observability.emitBoundary(
          eventName: 'tcrm.presentation_waiting',
          boundaryId: 'presentation',
          stage: 'presentation',
          owner: 'teacher_classroom_entry_section',
          result: 'loading',
          outcome: 'start',
          onceKey: 'presentation_loading_$generation',
          data: const <String, Object?>{'presentation_state': 'loading'},
        );
      },
      error: (error, stackTrace) {
        _observability.recordFailure('presentation');
        _observability.emitBoundary(
          eventName: 'tcrm.presentation_failed',
          boundaryId: 'presentation',
          stage: 'presentation',
          owner: 'teacher_classroom_entry_section',
          result: 'failed',
          outcome: 'failed',
          onceKey: 'presentation_failed_$generation',
          data: <String, Object?>{
            'presentation_state': 'failure',
            'failure_class': 'source_or_presentation_failure',
            'earliest_failure_boundary': _observability.earliestFailureBoundary,
          },
        );
      },
      data: (payload) {
        final counts = _presentationCounts(payload.items);
        _observability.emitBoundary(
          eventName: 'tcrm.view_model_composed',
          boundaryId: 'view_model_composition',
          stage: 'view_model_composition',
          owner: 'teacher_classroom_entry_section',
          result: 'composed',
          outcome: 'complete',
          onceKey: 'view_model_$generation',
          data: <String, Object?>{
            'view_model_item_count': payload.items.length,
            ...counts,
          },
        );
        _observability.emitBoundary(
          eventName: 'tcrm.widget_composition_completed',
          boundaryId: 'widget_composition',
          stage: 'widget_composition',
          owner: 'teacher_classroom_entry_section',
          result: 'composed',
          outcome: 'complete',
          onceKey: 'widget_composition_$generation',
          data: <String, Object?>{
            'rendered_item_count': payload.items.length,
            'presentation_state': payload.items.isEmpty ? 'empty' : 'data',
            ...counts,
          },
        );
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (!mounted) return;
          _observability.emitBoundary(
            eventName: 'tcrm.first_meaningful_visibility',
            boundaryId: 'first_meaningful_visibility',
            stage: 'presentation',
            owner: 'teacher_classroom_entry_section',
            result: payload.items.isEmpty ? 'empty_visible' : 'items_visible',
            outcome: 'complete',
            onceKey: 'visibility_$generation',
            data: <String, Object?>{
              'rendered_item_count': payload.items.length,
              'presentation_state': payload.items.isEmpty ? 'empty' : 'data',
              ...counts,
            },
          );
          _observability.emitBoundary(
            eventName: 'tcrm.first_interactivity',
            boundaryId: 'first_interactivity',
            stage: 'presentation',
            owner: 'teacher_classroom_entry_section',
            result: 'interactive',
            outcome: 'complete',
            onceKey: 'interactivity_$generation',
            data: <String, Object?>{
              'enabled_action_count':
                  counts['open_action_count']! +
                  counts['activate_action_count']!,
              'disabled_action_count': 0,
            },
          );
        });
      },
    );
  }
}

Map<String, int> _presentationCounts(
  List<TeacherCourseFamilyOperationalIndexItem> items,
) => <String, int>{
  'state_a_count': items
      .where(
        (item) =>
            item.operationalState ==
            TeacherCourseFamilyOperationalState.existingClassroom,
      )
      .length,
  'state_b_count': items
      .where(
        (item) =>
            item.operationalState ==
            TeacherCourseFamilyOperationalState.noCurrentClassroom,
      )
      .length,
  'state_c_count': items
      .where(
        (item) =>
            item.operationalState ==
            TeacherCourseFamilyOperationalState.unavailable,
      )
      .length,
  'open_action_count': items
      .where((item) => item.action is OpenTeacherClassroomAction)
      .length,
  'activate_action_count': items
      .where((item) => item.action is ActivateTeacherClassroomAction)
      .length,
  'no_action_count': items.where((item) => item.action == null).length,
};

class _TeacherClassroomEntries extends StatelessWidget {
  const _TeacherClassroomEntries({
    required this.items,
    required this.activatingCourseFamilyId,
    required this.onOpen,
    required this.onActivate,
  });

  final List<TeacherCourseFamilyOperationalIndexItem> items;
  final String? activatingCourseFamilyId;
  final ValueChanged<OpenTeacherClassroomAction> onOpen;
  final ValueChanged<ActivateTeacherClassroomAction> onActivate;

  @override
  Widget build(BuildContext context) {
    if (items.isEmpty) {
      return const _TeacherClassroomEntryEmpty();
    }

    return LayoutBuilder(
      builder: (context, constraints) {
        final wide =
            constraints.maxWidth >= 720 &&
            !_teacherClassroomEntryUsesLargeText(context);
        if (!wide) {
          return Column(
            key: _teacherClassroomEntryListKey,
            children: items
                .map(
                  (item) => Padding(
                    padding: const EdgeInsets.only(bottom: 12),
                    child: _TeacherClassroomEntryCard(
                      item: item,
                      activating:
                          activatingCourseFamilyId == item.courseFamilyId,
                      onOpen: onOpen,
                      onActivate: onActivate,
                    ),
                  ),
                )
                .toList(growable: false),
          );
        }
        return Wrap(
          key: _teacherClassroomEntryGridKey,
          spacing: 14,
          runSpacing: 14,
          children: items
              .map(
                (item) => SizedBox(
                  width: (constraints.maxWidth - 14) / 2,
                  child: _TeacherClassroomEntryCard(
                    item: item,
                    activating: activatingCourseFamilyId == item.courseFamilyId,
                    onOpen: onOpen,
                    onActivate: onActivate,
                  ),
                ),
              )
              .toList(growable: false),
        );
      },
    );
  }
}

class _TeacherClassroomEntryCard extends StatelessWidget {
  const _TeacherClassroomEntryCard({
    required this.item,
    required this.activating,
    required this.onOpen,
    required this.onActivate,
  });

  final TeacherCourseFamilyOperationalIndexItem item;
  final bool activating;
  final ValueChanged<OpenTeacherClassroomAction> onOpen;
  final ValueChanged<ActivateTeacherClassroomAction> onActivate;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final statusColor = switch (item.operationalState) {
      TeacherCourseFamilyOperationalState.existingClassroom =>
        theme.colorScheme.primary,
      TeacherCourseFamilyOperationalState.noCurrentClassroom =>
        theme.colorScheme.outline,
      TeacherCourseFamilyOperationalState.unavailable =>
        theme.colorScheme.error,
    };
    final statusLabel = switch (item.operationalState) {
      TeacherCourseFamilyOperationalState.existingClassroom =>
        'Aktivt klassrum',
      TeacherCourseFamilyOperationalState.noCurrentClassroom =>
        'Inget aktivt klassrum',
      TeacherCourseFamilyOperationalState.unavailable =>
        'Inte tillgängligt just nu',
    };
    return Semantics(
      container: true,
      focusable: item.action == null,
      excludeSemantics: item.action == null,
      role: item.action == null ? SemanticsRole.status : SemanticsRole.none,
      identifier: 'teacher-course-family-operational-item',
      label: item.action == null
          ? '${item.name}\n$statusLabel\n${_courseCountLabel(item.courseCount)}\nIngen åtgärd är tillgänglig.'
          : item.name,
      child: DecoratedBox(
        key: ValueKey<String>(
          'teacher-classroom-family-${item.courseFamilyId}',
        ),
        decoration: BoxDecoration(
          color: Colors.white.withValues(alpha: 0.09),
          borderRadius: BorderRadius.circular(18),
          border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
        ),
        child: Padding(
          padding: const EdgeInsets.all(18),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      item.name,
                      maxLines: _teacherClassroomEntryUsesLargeText(context)
                          ? null
                          : 2,
                      overflow: _teacherClassroomEntryUsesLargeText(context)
                          ? TextOverflow.visible
                          : TextOverflow.ellipsis,
                      style: theme.textTheme.titleMedium?.copyWith(
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                  ),
                  const SizedBox(width: 10),
                  _TeacherClassroomStateDot(color: statusColor),
                ],
              ),
              const SizedBox(height: 10),
              Text(
                statusLabel,
                style: theme.textTheme.bodyMedium?.copyWith(
                  color: statusColor,
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 8),
              Text(
                _courseCountLabel(item.courseCount),
                style: theme.textTheme.bodySmall?.copyWith(height: 1.4),
              ),
              const SizedBox(height: 18),
              Align(
                alignment: Alignment.centerLeft,
                child: _TeacherClassroomEntryAction(
                  item: item,
                  activating: activating,
                  onOpen: onOpen,
                  onActivate: onActivate,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  static String _courseCountLabel(int count) {
    if (count == 1) {
      return '1 kurs i kursfamiljen';
    }
    return '$count kurser i kursfamiljen';
  }
}

class _TeacherClassroomEntryAction extends StatelessWidget {
  const _TeacherClassroomEntryAction({
    required this.item,
    required this.activating,
    required this.onOpen,
    required this.onActivate,
  });

  final TeacherCourseFamilyOperationalIndexItem item;
  final bool activating;
  final ValueChanged<OpenTeacherClassroomAction> onOpen;
  final ValueChanged<ActivateTeacherClassroomAction> onActivate;

  @override
  Widget build(BuildContext context) {
    final action = item.action;
    if (action is OpenTeacherClassroomAction) {
      return GradientButton.icon(
        key: ValueKey<String>('teacher-classroom-open-${item.courseFamilyId}'),
        onPressed: () => onOpen(action),
        icon: const Icon(Icons.meeting_room_outlined),
        label: const Text('Öppna klassrum'),
      );
    }
    if (action is ActivateTeacherClassroomAction) {
      return GradientButton.tonal(
        key: ValueKey<String>(
          'teacher-classroom-activate-${item.courseFamilyId}',
        ),
        onPressed: activating ? null : () => onActivate(action),
        child: activating
            ? const SizedBox(
                width: 18,
                height: 18,
                child: CircularProgressIndicator(strokeWidth: 2),
              )
            : const Text('Aktivera klassrum'),
      );
    }
    return Text(
      'Ingen åtgärd är tillgänglig.',
      key: ValueKey<String>(
        'teacher-classroom-unavailable-${item.courseFamilyId}',
      ),
      style: Theme.of(context).textTheme.bodySmall,
    );
  }
}

class _TeacherClassroomStateDot extends StatelessWidget {
  const _TeacherClassroomStateDot({required this.color});

  final Color color;

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.16),
        shape: BoxShape.circle,
      ),
      child: Padding(
        padding: const EdgeInsets.all(6),
        child: Icon(Icons.circle, color: color, size: 10),
      ),
    );
  }
}

class _TeacherClassroomEntryLoading extends StatelessWidget {
  const _TeacherClassroomEntryLoading();

  @override
  Widget build(BuildContext context) {
    return Semantics(
      role: SemanticsRole.status,
      label: 'Klassrummen hämtas.',
      child: const ExcludeSemantics(
        child: Padding(
          padding: EdgeInsets.symmetric(vertical: 24),
          child: Center(child: CircularProgressIndicator()),
        ),
      ),
    );
  }
}

class _TeacherClassroomEntryError extends StatelessWidget {
  const _TeacherClassroomEntryError({
    required this.message,
    required this.onRetry,
  });

  final String message;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      container: true,
      explicitChildNodes: true,
      role: SemanticsRole.status,
      label: message,
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              message,
              style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                color: Theme.of(context).colorScheme.error,
              ),
            ),
            const SizedBox(height: 10),
            GradientButton.tonal(
              key: const ValueKey<String>('teacher-classroom-entry-retry'),
              autofocus: true,
              onPressed: onRetry,
              child: const Text('Försök igen'),
            ),
          ],
        ),
      ),
    );
  }
}

class _TeacherClassroomEntryEmpty extends StatelessWidget {
  const _TeacherClassroomEntryEmpty();

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 10),
      child: Text(
        'Inga kursfamiljer finns ännu.',
        style: Theme.of(context).textTheme.bodyMedium,
      ),
    );
  }
}

bool _teacherClassroomEntryUsesLargeText(BuildContext context) {
  return MediaQuery.textScalerOf(context).scale(14) >= 22.4;
}
