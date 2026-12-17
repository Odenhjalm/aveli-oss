import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/features/communication_central/application/teacher_communication_central_providers.dart';
import 'package:aveli/features/communication_central/data/teacher_communication_central_models.dart';
import 'package:aveli/features/teacher_operations/application/teacher_operations_observability_providers.dart';
import 'package:aveli/features/teacher_operations/data/teacher_operations_observability.dart';
import 'package:aveli/features/teacher_operations/data/teacher_operations_models.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/top_nav_action_buttons.dart';

const _tccuiFeatureId = 'teacher_communication_central';
const _tccuiRouteName = AppRoute.teacherCommunication;
const _tccuiRouteClass = 'teacher_authenticated_workspace';

class TeacherCommunicationCentralPage extends ConsumerStatefulWidget {
  const TeacherCommunicationCentralPage({super.key});

  @override
  ConsumerState<TeacherCommunicationCentralPage> createState() =>
      _TeacherCommunicationCentralPageState();
}

class _TeacherCommunicationCentralPageState
    extends ConsumerState<TeacherCommunicationCentralPage> {
  late final String _featureAttemptId = AveliObservability.newCorrelationId();
  late final TeacherOperationsObservabilityContext _observabilityContext =
      TeacherOperationsObservabilityContext(
        featureId: _tccuiFeatureId,
        featureAttemptId: _featureAttemptId,
        routeId: _tccuiRouteName,
        routeClass: _tccuiRouteClass,
      );
  var _mountCompleteEmitted = false;

  @override
  void initState() {
    super.initState();
    _emitPageMountEvent(
      eventName: 'tccui.feature_mount_start',
      result: 'start',
      outcome: 'start',
      featureAttemptId: _featureAttemptId,
    );
  }

  @override
  Widget build(BuildContext context) {
    if (!_mountCompleteEmitted) {
      _mountCompleteEmitted = true;
      _emitPageMountEvent(
        eventName: 'tccui.feature_mount_complete',
        result: 'mounted',
        outcome: 'complete',
        featureAttemptId: _featureAttemptId,
      );
    }
    return ProviderScope(
      overrides: [
        teacherOperationsObservabilityContextProvider.overrideWithValue(
          _observabilityContext,
        ),
      ],
      child: const _TeacherCommunicationCentralPageBody(),
    );
  }
}

class _TeacherCommunicationCentralPageBody extends ConsumerWidget {
  const _TeacherCommunicationCentralPageBody();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final viewModel = ref.watch(teacherCommunicationCentralViewModelProvider);
    final registry = ref.watch(
      teacherCommunicationCentralWorkspaceRegistryProvider,
    );
    return AppScaffold(
      title: 'Kommunikation',
      maxContentWidth: 1180,
      logoSize: 0,
      showHomeAction: false,
      onBack: () => context.goNamed(AppRoute.teacherHome),
      actions: const [TopNavActionButtons()],
      body: viewModel.when(
        loading: () => const _TccuiLoading(),
        error: (error, stackTrace) => _TccuiError(error: error),
        data: (model) => _TccuiShell(model: model, registry: registry),
      ),
    );
  }
}

void _emitPageMountEvent({
  required String eventName,
  required String result,
  required String outcome,
  required String featureAttemptId,
}) {
  AveliObservability.emit(
    eventName: eventName,
    category: ObservabilityCategory.api,
    phase: 'teacher_communication_startup_diagnostic',
    owner: 'teacher_communication_central_page',
    outcome: outcome,
    trace: AveliObservability.traceContext(correlationId: featureAttemptId),
    consolePrefix: '[TCCUI]',
    data: <String, Object?>{
      'feature_id': _tccuiFeatureId,
      'feature_attempt_id': featureAttemptId,
      'route_id': _tccuiRouteName,
      'route_class': _tccuiRouteClass,
      'boundary_id': 'feature_mount',
      'stage': 'feature_mount',
      'result': result,
    },
  );
}

class _TccuiLoading extends StatelessWidget {
  const _TccuiLoading();

  @override
  Widget build(BuildContext context) {
    return ListView(
      key: const ValueKey<String>('tccui-loading'),
      padding: const EdgeInsets.fromLTRB(16, 24, 16, 48),
      children: const [
        _SkeletonBlock(height: 96),
        SizedBox(height: 12),
        _SkeletonBlock(height: 220),
        SizedBox(height: 12),
        _SkeletonBlock(height: 220),
      ],
    );
  }
}

class _SkeletonBlock extends StatelessWidget {
  const _SkeletonBlock({required this.height});

  final double height;

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      borderRadius: BorderRadius.circular(8),
      borderColor: Colors.white.withValues(alpha: 0.12),
      child: SizedBox(
        height: height,
        child: const Center(child: CircularProgressIndicator(strokeWidth: 2)),
      ),
    );
  }
}

class _TccuiError extends ConsumerWidget {
  const _TccuiError({required this.error});

  final Object error;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final message = error is AppFailure
        ? (error as AppFailure).message
        : 'Kommunikationsytan kunde inte lasa lararprojectionen.';
    return Center(
      key: const ValueKey<String>('tccui-error'),
      child: GlassCard(
        borderRadius: BorderRadius.circular(8),
        borderColor: theme.colorScheme.error.withValues(alpha: 0.35),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.error_outline, color: theme.colorScheme.error, size: 40),
            const SizedBox(height: 12),
            Text(message, textAlign: TextAlign.center),
            const SizedBox(height: 16),
            FilledButton.icon(
              onPressed: () =>
                  ref.invalidate(teacherCommunicationCentralViewModelProvider),
              icon: const Icon(Icons.refresh),
              label: const Text('Uppdatera'),
            ),
          ],
        ),
      ),
    );
  }
}

class _TccuiShell extends ConsumerWidget {
  const _TccuiShell({required this.model, required this.registry});

  final TeacherCommunicationCentralViewModel model;
  final List<TccuiWorkspaceRegistration> registry;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final active = _registrationFor(model.runtime.activeWorkspace, registry);
    return LayoutBuilder(
      builder: (context, constraints) {
        final wide = constraints.maxWidth >= 920;
        if (wide) {
          return Row(
            key: const ValueKey<String>('tccui-wide-shell'),
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              SizedBox(
                width: 264,
                child: _WorkspaceNavigation(
                  registry: registry,
                  activeWorkspace: active.id,
                ),
              ),
              const SizedBox(width: 16),
              Expanded(
                child: _WorkspaceViewport(
                  model: model,
                  registry: registry,
                  registration: active,
                  wide: true,
                ),
              ),
            ],
          );
        }
        return Column(
          key: const ValueKey<String>('tccui-narrow-shell'),
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            _WorkspaceTabBar(registry: registry, activeWorkspace: active.id),
            const SizedBox(height: 12),
            Expanded(
              child: _WorkspaceViewport(
                model: model,
                registry: registry,
                registration: active,
                wide: false,
              ),
            ),
          ],
        );
      },
    );
  }
}

class _WorkspaceNavigation extends ConsumerWidget {
  const _WorkspaceNavigation({
    required this.registry,
    required this.activeWorkspace,
  });

  final List<TccuiWorkspaceRegistration> registry;
  final TccuiWorkspaceId activeWorkspace;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: ListView(
        key: const ValueKey<String>('tccui-workspace-navigation'),
        padding: const EdgeInsets.all(12),
        children: [
          for (final group in TccuiWorkspaceGroup.values) ...[
            _NavigationGroupLabel(group: group),
            for (final workspace in registry.where(
              (item) => item.group == group,
            ))
              _WorkspaceNavButton(
                workspace: workspace,
                active: workspace.id == activeWorkspace,
              ),
            const SizedBox(height: 10),
          ],
        ],
      ),
    );
  }
}

class _NavigationGroupLabel extends StatelessWidget {
  const _NavigationGroupLabel({required this.group});

  final TccuiWorkspaceGroup group;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(8, 10, 8, 6),
      child: Text(
        group.label,
        style: Theme.of(context).textTheme.labelSmall?.copyWith(
          fontWeight: FontWeight.w700,
          color: Theme.of(context).colorScheme.onSurfaceVariant,
        ),
      ),
    );
  }
}

class _WorkspaceNavButton extends ConsumerWidget {
  const _WorkspaceNavButton({required this.workspace, required this.active});

  final TccuiWorkspaceRegistration workspace;
  final bool active;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final icon = Icon(_workspaceIcon(workspace.id), size: 18);
    final label = Text(
      workspace.shortLabel,
      maxLines: 1,
      overflow: TextOverflow.ellipsis,
    );
    void handlePressed() {
      ref
          .read(teacherCommunicationCentralControllerProvider.notifier)
          .selectWorkspace(workspace.id);
    }

    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: SizedBox(
        key: ValueKey<String>('tccui-nav-${workspace.id.name}'),
        height: 40,
        width: double.infinity,
        child: active
            ? FilledButton.tonalIcon(
                onPressed: handlePressed,
                icon: icon,
                label: label,
              )
            : TextButton.icon(
                onPressed: handlePressed,
                icon: icon,
                label: label,
              ),
      ),
    );
  }
}

class _WorkspaceTabBar extends ConsumerWidget {
  const _WorkspaceTabBar({
    required this.registry,
    required this.activeWorkspace,
  });

  final List<TccuiWorkspaceRegistration> registry;
  final TccuiWorkspaceId activeWorkspace;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return SizedBox(
      height: 48,
      child: ListView.separated(
        key: const ValueKey<String>('tccui-workspace-tabs'),
        scrollDirection: Axis.horizontal,
        itemCount: registry.length,
        separatorBuilder: (context, index) => const SizedBox(width: 8),
        itemBuilder: (context, index) {
          final workspace = registry[index];
          return ChoiceChip(
            selected: workspace.id == activeWorkspace,
            avatar: Icon(_workspaceIcon(workspace.id), size: 18),
            label: Text(workspace.shortLabel),
            onSelected: (_) => ref
                .read(teacherCommunicationCentralControllerProvider.notifier)
                .selectWorkspace(workspace.id),
          );
        },
      ),
    );
  }
}

class _WorkspaceViewport extends ConsumerWidget {
  const _WorkspaceViewport({
    required this.model,
    required this.registry,
    required this.registration,
    required this.wide,
  });

  final TeacherCommunicationCentralViewModel model;
  final List<TccuiWorkspaceRegistration> registry;
  final TccuiWorkspaceRegistration registration;
  final bool wide;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    if (registration.id == TccuiWorkspaceId.overview) {
      final overview = ref.watch(teacherCommunicationOverviewWorkspaceProvider);
      final state = _overviewProjectionState(overview);
      final overviewModel =
          overview.asData?.value ?? TccuiOverviewWorkspaceModel.canonical;
      return ListView(
        key: ValueKey<String>('tccui-workspace-${registration.id.name}'),
        padding: EdgeInsets.fromLTRB(0, wide ? 0 : 4, 0, 48),
        children: [
          _WorkspaceHeader(
            registration: registration,
            state: state,
            model: model,
            sourceAuthority: overviewModel.sourceAuthority,
            projectionVersion: overviewModel.projectionVersion,
            onRefresh: () => _refreshOverviewWorkspace(ref),
          ),
          const SizedBox(height: 12),
          if (!model.runtime.context.isEmpty) ...[
            _ContextStrip(contextState: model.runtime.context),
            const SizedBox(height: 12),
          ],
          _OverviewWorkspace(overview: overview),
        ],
      );
    }

    if (registration.id == TccuiWorkspaceId.health) {
      final health = ref.watch(teacherCommunicationHealthWorkspaceProvider);
      final state = _healthProjectionState(health);
      final healthModel =
          health.asData?.value ??
          TccuiCommunicationHealthWorkspaceModel.canonical;
      return ListView(
        key: ValueKey<String>('tccui-workspace-${registration.id.name}'),
        padding: EdgeInsets.fromLTRB(0, wide ? 0 : 4, 0, 48),
        children: [
          _WorkspaceHeader(
            registration: registration,
            state: state,
            model: model,
            sourceAuthority: healthModel.sourceAuthority,
            projectionVersion: healthModel.projectionVersion,
            onRefresh: () => _refreshHealthWorkspace(ref),
          ),
          const SizedBox(height: 12),
          if (!model.runtime.context.isEmpty) ...[
            _ContextStrip(contextState: model.runtime.context),
            const SizedBox(height: 12),
          ],
          _HealthWorkspace(health: health),
        ],
      );
    }

    if (tccuiIsBlockBWorkspace(registration.id)) {
      final workspace = ref.watch(
        teacherCommunicationAdoptedWorkspaceProvider(registration.id),
      );
      final state = _adoptedWorkspaceProjectionState(
        workspace,
        registration.id,
      );
      final workspaceModel =
          workspace.asData?.value ??
          TccuiAdoptedWorkspaceModel.canonical(registration.id);
      return ListView(
        key: ValueKey<String>('tccui-workspace-${registration.id.name}'),
        padding: EdgeInsets.fromLTRB(0, wide ? 0 : 4, 0, 48),
        children: [
          _WorkspaceHeader(
            registration: registration,
            state: state,
            model: model,
            sourceAuthority: workspaceModel.sourceAuthority,
            projectionVersion: workspaceModel.projectionVersion,
            onRefresh: () => _refreshAdoptedWorkspace(ref, registration.id),
          ),
          const SizedBox(height: 12),
          if (!model.runtime.context.isEmpty) ...[
            _ContextStrip(contextState: model.runtime.context),
            const SizedBox(height: 12),
          ],
          _AdoptedWorkspace(registration: registration, workspace: workspace),
        ],
      );
    }

    final state = model.stateFor(registration.id);
    return ListView(
      key: ValueKey<String>('tccui-workspace-${registration.id.name}'),
      padding: EdgeInsets.fromLTRB(0, wide ? 0 : 4, 0, 48),
      children: [
        _WorkspaceHeader(
          registration: registration,
          state: state,
          model: model,
          onRefresh: () =>
              ref.invalidate(teacherCommunicationCentralViewModelProvider),
        ),
        const SizedBox(height: 12),
        if (!model.runtime.context.isEmpty) ...[
          _ContextStrip(contextState: model.runtime.context),
          const SizedBox(height: 12),
        ],
        switch (registration.id) {
          TccuiWorkspaceId.overview => _OverviewWorkspace(
            overview: AsyncValue.data(TccuiOverviewWorkspaceModel.canonical),
          ),
          TccuiWorkspaceId.relationshipFeed => _RelationshipFeedWorkspace(
            model: model,
          ),
          TccuiWorkspaceId.relationships => _RelationshipsWorkspace(
            model: model,
          ),
          TccuiWorkspaceId.journeys => _JourneysWorkspace(model: model),
          TccuiWorkspaceId.compose => _ComposeWorkspace(model: model),
          TccuiWorkspaceId.campaigns => _ProjectionWorkspace(
            registration: registration,
            state: state,
            points: const [
              'Campaign Projection',
              'Communication Projection',
              'Audience Resolution summary',
            ],
          ),
          TccuiWorkspaceId.automations => _ProjectionWorkspace(
            registration: registration,
            state: state,
            points: const [
              'Policy projection',
              'Automation state projection',
              'Campaign and scheduling relationship',
            ],
          ),
          TccuiWorkspaceId.offers => _OffersWorkspace(
            model: model,
            state: state,
          ),
          TccuiWorkspaceId.scheduling => _ProjectionWorkspace(
            registration: registration,
            state: state,
            points: const [
              'Scheduling Summary',
              'Communication Scheduling',
              'Accepted Calendar/Booking context',
            ],
          ),
          TccuiWorkspaceId.history => _ProjectionWorkspace(
            registration: registration,
            state: state,
            points: const [
              'Communication History',
              'Communication Projection',
              'Permitted Acceptance Evidence',
            ],
          ),
          TccuiWorkspaceId.delivery => _ProjectionWorkspace(
            registration: registration,
            state: state,
            points: const [
              'Delivery Projection',
              'Evidence summary',
              'Retry and Recovery projection',
            ],
          ),
          TccuiWorkspaceId.health => _HealthWorkspace(
            health: AsyncValue.data(
              TccuiCommunicationHealthWorkspaceModel.canonical,
            ),
          ),
          TccuiWorkspaceId.settings => _ProjectionWorkspace(
            registration: registration,
            state: state,
            points: const [
              'Preferences configuration area',
              'Policies configuration area',
              'Communication Intent policy surfaces',
            ],
          ),
          TccuiWorkspaceId.insights => _ProjectionWorkspace(
            registration: registration,
            state: state,
            points: const [
              'Insight Projection',
              'AI explanation',
              'History and relationship context',
            ],
          ),
          TccuiWorkspaceId.marketplace => _ProjectionWorkspace(
            registration: registration,
            state: state,
            points: const [
              'Future Marketplace Projection',
              'Communication Projection',
              'Relationship operations context',
            ],
          ),
          TccuiWorkspaceId.bookings => _ProjectionWorkspace(
            registration: registration,
            state: state,
            points: const [
              'Future Booking Projection',
              'Marketplace context projection',
              'Communication Projection',
            ],
          ),
          TccuiWorkspaceId.sittningar => _ProjectionWorkspace(
            registration: registration,
            state: state,
            points: const [
              'Future Sittning Projection',
              'Booking and Marketplace context',
              'Communication Projection',
            ],
          ),
          TccuiWorkspaceId.ai => _AiWorkspace(state: state),
        },
      ],
    );
  }
}

TccuiProjectionState _overviewProjectionState(
  AsyncValue<TccuiOverviewWorkspaceModel> overview,
) {
  return overview.when(
    data: (model) => model.state,
    error: (_, _) => TccuiProjectionState.overviewSummaryUnavailable,
    loading: () => TccuiProjectionState.overviewSummaryLoading,
  );
}

TccuiProjectionState _healthProjectionState(
  AsyncValue<TccuiCommunicationHealthWorkspaceModel> health,
) {
  return health.when(
    data: (model) => model.state,
    error: (_, _) => TccuiProjectionState.communicationHealthUnavailable,
    loading: () => TccuiProjectionState.communicationHealthLoading,
  );
}

TccuiProjectionState _adoptedWorkspaceProjectionState(
  AsyncValue<TccuiAdoptedWorkspaceModel> workspace,
  TccuiWorkspaceId workspaceId,
) {
  final spec = tccuiAdoptedWorkspaceSpecFor(workspaceId);
  return workspace.when(
    data: (model) => model.state,
    error: (_, _) => TccuiProjectionState(
      kind: TccuiProjectionStateKind.unavailable,
      authority: spec.sourceAuthority,
      description:
          '${workspaceId.name} kunde inte hydrera lokalt utan att blockera skalet.',
    ),
    loading: () => TccuiProjectionState(
      kind: TccuiProjectionStateKind.uncertain,
      authority: spec.sourceAuthority,
      description:
          '${workspaceId.name} hydrerar lokalt utan Teacher Operations-startup.',
    ),
  );
}

class _WorkspaceHeader extends StatelessWidget {
  const _WorkspaceHeader({
    required this.registration,
    required this.state,
    required this.model,
    required this.onRefresh,
    this.sourceAuthority,
    this.projectionVersion,
  });

  final TccuiWorkspaceRegistration registration;
  final TccuiProjectionState state;
  final TeacherCommunicationCentralViewModel model;
  final VoidCallback onRefresh;
  final String? sourceAuthority;
  final String? projectionVersion;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return GlassCard(
      key: const ValueKey<String>('tccui-workspace-header'),
      borderRadius: BorderRadius.circular(8),
      opacity: 0.14,
      borderColor: Colors.white.withValues(alpha: 0.14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Icon(_workspaceIcon(registration.id), size: 28),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      registration.label,
                      style: theme.textTheme.headlineSmall?.copyWith(
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                    const SizedBox(height: 4),
                    Text(
                      registration.question,
                      style: theme.textTheme.bodyMedium?.copyWith(
                        color: theme.colorScheme.onSurfaceVariant,
                      ),
                    ),
                  ],
                ),
              ),
              IconButton(
                tooltip: 'Uppdatera',
                onPressed: onRefresh,
                icon: const Icon(Icons.refresh),
              ),
            ],
          ),
          const SizedBox(height: 14),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              _StateChip(state: state),
              _MiniChip(label: registration.phase),
              _MiniChip(
                label: 'Kalla: ${sourceAuthority ?? model.sourceAuthority}',
              ),
              _MiniChip(
                label:
                    'Version: ${projectionVersion ?? model.projectionVersion}',
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _ContextStrip extends ConsumerWidget {
  const _ContextStrip({required this.contextState});

  final TccuiOperationalContext contextState;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return DecoratedBox(
      key: const ValueKey<String>('tccui-context-strip'),
      decoration: BoxDecoration(
        color: Theme.of(
          context,
        ).colorScheme.primaryContainer.withValues(alpha: 0.38),
        borderRadius: BorderRadius.circular(8),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
        child: Row(
          children: [
            const Icon(Icons.my_location_outlined, size: 18),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                contextState.summary,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
              ),
            ),
            TextButton.icon(
              onPressed: () => ref
                  .read(teacherCommunicationCentralControllerProvider.notifier)
                  .clearContext(),
              icon: const Icon(Icons.close, size: 18),
              label: const Text('Rensa'),
            ),
          ],
        ),
      ),
    );
  }
}

class _OverviewWorkspace extends StatelessWidget {
  const _OverviewWorkspace({required this.overview});

  final AsyncValue<TccuiOverviewWorkspaceModel> overview;

  @override
  Widget build(BuildContext context) {
    return overview.when(
      data: (model) {
        if (model.summaries.isEmpty) {
          return const KeyedSubtree(
            key: ValueKey<String>('tccui-overview-empty'),
            child: _EmptyPanel(
              label: 'Oversikten har inga kanoniska sammanfattningar.',
            ),
          );
        }
        return Column(
          key: const ValueKey<String>('tccui-overview-workspace'),
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            _ProjectionStateBanner(state: model.state),
            const SizedBox(height: 12),
            _OverviewSummaryGrid(summaries: model.summaries),
          ],
        );
      },
      error: (error, stackTrace) => _OverviewWorkspaceError(error: error),
      loading: () => const _OverviewWorkspaceLoading(),
    );
  }
}

class _OverviewWorkspaceLoading extends StatelessWidget {
  const _OverviewWorkspaceLoading();

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      key: const ValueKey<String>('tccui-overview-loading'),
      borderRadius: BorderRadius.circular(8),
      borderColor: Colors.white.withValues(alpha: 0.12),
      child: const Row(
        children: [
          SizedBox(
            width: 22,
            height: 22,
            child: CircularProgressIndicator(strokeWidth: 2),
          ),
          SizedBox(width: 12),
          Expanded(
            child: Text('Oversiktens lokala Workspace-hydrering pagar.'),
          ),
        ],
      ),
    );
  }
}

class _OverviewWorkspaceError extends ConsumerWidget {
  const _OverviewWorkspaceError({required this.error});

  final Object error;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final message = error is AppFailure
        ? (error as AppFailure).message
        : 'Oversiktens lokala Workspace-hydrering kunde inte genomforas.';
    return GlassCard(
      key: const ValueKey<String>('tccui-overview-error'),
      borderRadius: BorderRadius.circular(8),
      borderColor: theme.colorScheme.error.withValues(alpha: 0.35),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(Icons.error_outline, color: theme.colorScheme.error),
          const SizedBox(width: 12),
          Expanded(child: Text(message)),
          const SizedBox(width: 12),
          IconButton(
            tooltip: 'Uppdatera',
            onPressed: () => _refreshOverviewWorkspace(ref),
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
    );
  }
}

class _OverviewSummaryGrid extends StatelessWidget {
  const _OverviewSummaryGrid({required this.summaries});

  final List<TccuiWorkspaceSummaryView> summaries;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final columns = constraints.maxWidth >= 760 ? 3 : 1;
        final spacing = 10.0;
        final width =
            (constraints.maxWidth - spacing * (columns - 1)) / columns;
        return Wrap(
          spacing: spacing,
          runSpacing: spacing,
          children: [
            for (final summary in summaries)
              SizedBox(
                width: width,
                child: _OverviewSummaryCard(summary: summary),
              ),
          ],
        );
      },
    );
  }
}

class _OverviewSummaryCard extends StatelessWidget {
  const _OverviewSummaryCard({required this.summary});

  final TccuiWorkspaceSummaryView summary;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return GlassCard(
      key: ValueKey<String>('tccui-overview-summary-${summary.id}'),
      borderRadius: BorderRadius.circular(8),
      borderColor: Colors.white.withValues(alpha: 0.12),
      child: SizedBox(
        height: 244,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Icon(Icons.summarize_outlined, size: 22),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    summary.label,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: theme.textTheme.titleSmall?.copyWith(
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 10),
            Text(summary.purpose, maxLines: 2, overflow: TextOverflow.ellipsis),
            const Spacer(),
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: [
                _MiniChip(label: 'Agare: ${summary.owner}'),
                _MiniChip(label: 'Freshness: ${summary.freshness.label}'),
                _MiniChip(label: 'Authority: ${summary.representedAuthority}'),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

void _refreshOverviewWorkspace(WidgetRef ref) {
  ref.invalidate(teacherCommunicationSummaryLayerProvider);
  ref.invalidate(teacherCommunicationOverviewWorkspaceProvider);
}

void _refreshHealthWorkspace(WidgetRef ref) {
  ref.invalidate(teacherCommunicationHealthWorkspaceProvider);
}

void _refreshAdoptedWorkspace(WidgetRef ref, TccuiWorkspaceId workspace) {
  ref.invalidate(teacherCommunicationAdoptedWorkspaceProvider(workspace));
}

class _AdoptedWorkspace extends StatelessWidget {
  const _AdoptedWorkspace({
    required this.registration,
    required this.workspace,
  });

  final TccuiWorkspaceRegistration registration;
  final AsyncValue<TccuiAdoptedWorkspaceModel> workspace;

  @override
  Widget build(BuildContext context) {
    return workspace.when(
      data: (model) {
        final summary = model.producedSummary;
        return Column(
          key: ValueKey<String>(
            'tccui-adopted-workspace-${registration.id.name}',
          ),
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            _ProjectionWorkspace(
              registration: registration,
              state: model.state,
              points: [
                if (summary != null) summary.label,
                for (final item in model.evidence) item.label,
                for (final action in model.delegatedActions)
                  'Delegated action: ${action.label}',
                for (final placement in model.conceptPlacements)
                  '${placement.name}: ${placement.classification}',
              ],
            ),
            if (summary != null) ...[
              const SizedBox(height: 12),
              _ProducedSummaryCard(summary: summary),
            ],
            const SizedBox(height: 12),
            _WorkspaceEvidenceList(evidence: model.evidence),
            if (model.delegatedActions.isNotEmpty) ...[
              const SizedBox(height: 12),
              _DelegatedActionList(actions: model.delegatedActions),
            ],
            if (model.conceptPlacements.isNotEmpty) ...[
              const SizedBox(height: 12),
              _ConceptPlacementList(placements: model.conceptPlacements),
            ],
            const SizedBox(height: 12),
            _MetricGrid(
              metrics: [
                _Metric(
                  'Producerade Summarys',
                  model.producedSummaries.length.toString(),
                  Icons.summarize_outlined,
                ),
                _Metric(
                  'Degraderad evidens',
                  model.degradedEvidenceCount.toString(),
                  Icons.update_disabled_outlined,
                ),
              ],
            ),
          ],
        );
      },
      error: (error, stackTrace) =>
          _AdoptedWorkspaceError(error: error, workspace: registration.id),
      loading: () => _AdoptedWorkspaceLoading(workspace: registration.id),
    );
  }
}

class _AdoptedWorkspaceLoading extends StatelessWidget {
  const _AdoptedWorkspaceLoading({required this.workspace});

  final TccuiWorkspaceId workspace;

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      key: ValueKey<String>('tccui-adopted-loading-${workspace.name}'),
      borderRadius: BorderRadius.circular(8),
      borderColor: Colors.white.withValues(alpha: 0.12),
      child: Row(
        children: [
          const SizedBox(
            width: 22,
            height: 22,
            child: CircularProgressIndicator(strokeWidth: 2),
          ),
          const SizedBox(width: 12),
          Expanded(child: Text('${workspace.name} hydrerar lokalt.')),
        ],
      ),
    );
  }
}

class _AdoptedWorkspaceError extends ConsumerWidget {
  const _AdoptedWorkspaceError({required this.error, required this.workspace});

  final Object error;
  final TccuiWorkspaceId workspace;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final message = error is AppFailure
        ? (error as AppFailure).message
        : '${workspace.name} kunde inte hydrera lokalt.';
    return GlassCard(
      key: ValueKey<String>('tccui-adopted-error-${workspace.name}'),
      borderRadius: BorderRadius.circular(8),
      borderColor: theme.colorScheme.error.withValues(alpha: 0.35),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(Icons.error_outline, color: theme.colorScheme.error),
          const SizedBox(width: 12),
          Expanded(child: Text(message)),
          const SizedBox(width: 12),
          IconButton(
            tooltip: 'Uppdatera',
            onPressed: () => _refreshAdoptedWorkspace(ref, workspace),
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
    );
  }
}

class _ProducedSummaryCard extends StatelessWidget {
  const _ProducedSummaryCard({required this.summary});

  final TccuiWorkspaceSummaryView summary;

  @override
  Widget build(BuildContext context) {
    final consumers = summary.consumers.map((id) => id.name).join(', ');
    return GlassCard(
      key: ValueKey<String>('tccui-produced-summary-${summary.id}'),
      borderRadius: BorderRadius.circular(8),
      borderColor: Colors.white.withValues(alpha: 0.12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            summary.label,
            style: Theme.of(
              context,
            ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 8),
          Text(summary.purpose),
          const SizedBox(height: 12),
          Wrap(
            spacing: 6,
            runSpacing: 6,
            children: [
              _MiniChip(label: 'Agare: ${summary.owner}'),
              _MiniChip(label: 'Konsumenter: $consumers'),
              _MiniChip(label: 'Freshness: ${summary.freshness.label}'),
              _MiniChip(label: 'Authority: ${summary.representedAuthority}'),
            ],
          ),
        ],
      ),
    );
  }
}

class _WorkspaceEvidenceList extends StatelessWidget {
  const _WorkspaceEvidenceList({required this.evidence});

  final List<TccuiWorkspaceEvidenceView> evidence;

  @override
  Widget build(BuildContext context) {
    if (evidence.isEmpty) {
      return const _EmptyPanel(label: 'Ingen lokal Workspace-evidens.');
    }
    return Column(
      key: const ValueKey<String>('tccui-workspace-evidence'),
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final item in evidence)
          Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: GlassCard(
              key: ValueKey<String>('tccui-workspace-evidence-${item.id}'),
              borderRadius: BorderRadius.circular(8),
              borderColor: Colors.white.withValues(alpha: 0.12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    item.label,
                    style: Theme.of(context).textTheme.titleSmall?.copyWith(
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                  const SizedBox(height: 8),
                  Text(item.purpose),
                  const SizedBox(height: 10),
                  Wrap(
                    spacing: 6,
                    runSpacing: 6,
                    children: [
                      _MiniChip(label: 'Kalla: ${item.sourceAuthority}'),
                      _MiniChip(label: 'Freshness: ${item.freshness.label}'),
                    ],
                  ),
                ],
              ),
            ),
          ),
      ],
    );
  }
}

class _DelegatedActionList extends StatelessWidget {
  const _DelegatedActionList({required this.actions});

  final List<TccuiDelegatedActionView> actions;

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      key: const ValueKey<String>('tccui-delegated-actions'),
      borderRadius: BorderRadius.circular(8),
      borderColor: Colors.white.withValues(alpha: 0.12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Delegerade handlingar',
            style: Theme.of(
              context,
            ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 12),
          for (final action in actions)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: ListTile(
                key: ValueKey<String>('tccui-delegated-action-${action.id}'),
                leading: const Icon(Icons.call_made_outlined),
                title: Text(action.label),
                subtitle: Text(
                  '${action.purpose}\nAgare: ${action.ownerAuthority}',
                ),
                isThreeLine: true,
              ),
            ),
        ],
      ),
    );
  }
}

class _ConceptPlacementList extends StatelessWidget {
  const _ConceptPlacementList({required this.placements});

  final List<TccuiNonWorkspaceConceptPlacement> placements;

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      key: const ValueKey<String>('tccui-concept-placement'),
      borderRadius: BorderRadius.circular(8),
      borderColor: Colors.white.withValues(alpha: 0.12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Icke-Workspace placering',
            style: Theme.of(
              context,
            ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 12),
          for (final placement in placements)
            ListTile(
              key: ValueKey<String>('tccui-concept-${placement.name}'),
              leading: const Icon(Icons.account_tree_outlined),
              title: Text(placement.name),
              subtitle: Text(
                '${placement.classification}\nKalla: ${placement.upstreamAuthority}',
              ),
              isThreeLine: true,
            ),
        ],
      ),
    );
  }
}

class _RelationshipFeedWorkspace extends StatelessWidget {
  const _RelationshipFeedWorkspace({required this.model});

  final TeacherCommunicationCentralViewModel model;

  @override
  Widget build(BuildContext context) {
    return _AttentionList(
      title: 'Relationsflode',
      items: model.attention,
      emptyLabel: 'Inga feedposter i tillganglig kallprojection.',
      feedMode: true,
    );
  }
}

class _RelationshipsWorkspace extends ConsumerWidget {
  const _RelationshipsWorkspace({required this.model});

  final TeacherCommunicationCentralViewModel model;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    if (model.relationships.isEmpty) {
      return const _EmptyPanel(label: 'Inga relationer i kallprojectionen.');
    }
    return Column(
      children: [
        for (final relationship in model.relationships)
          Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: GlassCard(
              key: ValueKey<String>('tccui-relationship-${relationship.rowId}'),
              borderRadius: BorderRadius.circular(8),
              borderColor: Colors.white.withValues(alpha: 0.12),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Icon(Icons.person_outline),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          '${relationship.learnerName} - ${relationship.courseTitle}',
                          style: Theme.of(context).textTheme.titleMedium
                              ?.copyWith(fontWeight: FontWeight.w700),
                        ),
                        const SizedBox(height: 4),
                        Text(relationship.progressLabel),
                        const SizedBox(height: 4),
                        Text(
                          'Uppmarksamhet: ${relationship.attentionSeverity}',
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 8),
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      OutlinedButton.icon(
                        onPressed: () => _focusRelationship(ref, relationship),
                        icon: const Icon(Icons.center_focus_strong, size: 18),
                        label: const Text('Fokus'),
                      ),
                      if (_canOpenRelationship(relationship))
                        FilledButton.icon(
                          onPressed: () =>
                              _openRelationship(context, relationship),
                          icon: const Icon(Icons.open_in_new, size: 18),
                          label: const Text('Oppna'),
                        ),
                    ],
                  ),
                ],
              ),
            ),
          ),
      ],
    );
  }

  void _focusRelationship(WidgetRef ref, TccuiRelationshipView relationship) {
    ref
        .read(teacherCommunicationCentralControllerProvider.notifier)
        .setContext(
          TccuiOperationalContext(
            learnerId: relationship.learnerId,
            learnerName: relationship.learnerName,
            courseId: relationship.courseId,
            courseTitle: relationship.courseTitle,
          ),
        );
  }

  bool _canOpenRelationship(TccuiRelationshipView relationship) {
    return !_blank(relationship.learnerId) && !_blank(relationship.courseId);
  }

  void _openRelationship(
    BuildContext context,
    TccuiRelationshipView relationship,
  ) {
    context.goNamed(
      AppRoute.teacherLearnerDetail,
      pathParameters: {
        'learnerId': relationship.learnerId!.trim(),
        'courseId': relationship.courseId!.trim(),
      },
    );
  }
}

class _JourneysWorkspace extends StatelessWidget {
  const _JourneysWorkspace({required this.model});

  final TeacherCommunicationCentralViewModel model;

  @override
  Widget build(BuildContext context) {
    if (model.journeys.isEmpty) {
      return const _EmptyPanel(label: 'Inga resor i kallprojectionen.');
    }
    return Column(
      children: [
        for (final journey in model.journeys)
          Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: GlassCard(
              borderRadius: BorderRadius.circular(8),
              borderColor: Colors.white.withValues(alpha: 0.12),
              child: ListTile(
                leading: const Icon(Icons.route_outlined),
                title: Text('${journey.learnerName} - ${journey.courseTitle}'),
                subtitle: Text(
                  '${journey.currentLessonTitle}\n${journey.progressLabel}',
                ),
                isThreeLine: true,
              ),
            ),
          ),
      ],
    );
  }
}

class _ComposeWorkspace extends StatelessWidget {
  const _ComposeWorkspace({required this.model});

  final TeacherCommunicationCentralViewModel model;

  static const _intents = [
    'Annonsera',
    'Guida lektion',
    'Paminna',
    'Folja upp',
    'Erbjudande',
    'Aterhamtning',
    'Bokning',
    'Sittning',
    'Marketplace',
    'Manuell relationstext',
    'AI-assisterat utkast',
  ];

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      key: const ValueKey<String>('tccui-compose-workspace'),
      borderRadius: BorderRadius.circular(8),
      borderColor: Colors.white.withValues(alpha: 0.12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Intent forst',
            style: Theme.of(
              context,
            ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 12),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              for (final intent in _intents)
                OutlinedButton.icon(
                  onPressed: null,
                  icon: const Icon(Icons.lock_outline, size: 18),
                  label: Text(intent),
                ),
            ],
          ),
          const SizedBox(height: 16),
          _ProjectionStateBanner(
            state: TccuiProjectionState.communicationDelegationBlocked,
          ),
          if (!model.runtime.context.isEmpty) ...[
            const SizedBox(height: 12),
            Text('Aktiv kontext: ${model.runtime.context.summary}'),
          ],
        ],
      ),
    );
  }
}

class _OffersWorkspace extends StatelessWidget {
  const _OffersWorkspace({required this.model, required this.state});

  final TeacherCommunicationCentralViewModel model;
  final TccuiProjectionState state;

  @override
  Widget build(BuildContext context) {
    final purchasable = model.courses
        .where((course) => course.purchasable)
        .toList();
    return Column(
      children: [
        _ProjectionWorkspace(
          registration: _registrationFor(
            TccuiWorkspaceId.offers,
            tccuiWorkspaceRegistry,
          ),
          state: state,
          points: const [
            'Offer Projection',
            'Commerce and membership projection',
            'Communication Projection',
          ],
        ),
        if (purchasable.isNotEmpty) ...[
          const SizedBox(height: 12),
          _CourseSignalList(
            title: 'Kursprojection med kopbarhet',
            courses: purchasable,
          ),
        ],
      ],
    );
  }
}

class _HealthWorkspace extends StatelessWidget {
  const _HealthWorkspace({required this.health});

  final AsyncValue<TccuiCommunicationHealthWorkspaceModel> health;

  @override
  Widget build(BuildContext context) {
    return health.when(
      data: (model) => Column(
        key: const ValueKey<String>('tccui-health-workspace'),
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _ProjectionWorkspace(
            registration: _registrationFor(
              TccuiWorkspaceId.health,
              tccuiWorkspaceRegistry,
            ),
            state: model.state,
            points: const [
              'Communication Health Summary',
              'Harledd uppmarksamhet',
              'Harledd kommunikationsrisk',
              'Harledd operativ konfidens',
            ],
          ),
          const SizedBox(height: 12),
          _HealthSummaryCard(summary: model.producedSummary),
          const SizedBox(height: 12),
          _HealthEvidenceList(evidence: model.evidence),
          const SizedBox(height: 12),
          _MetricGrid(
            metrics: [
              _Metric(
                'Producerade Summarys',
                model.producedSummaries.length.toString(),
                Icons.summarize_outlined,
              ),
              _Metric(
                'Degraderad evidens',
                model.degradedEvidenceCount.toString(),
                Icons.health_and_safety_outlined,
              ),
            ],
          ),
        ],
      ),
      error: (error, stackTrace) => _HealthWorkspaceError(error: error),
      loading: () => const _HealthWorkspaceLoading(),
    );
  }
}

class _HealthWorkspaceLoading extends StatelessWidget {
  const _HealthWorkspaceLoading();

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      key: const ValueKey<String>('tccui-health-loading'),
      borderRadius: BorderRadius.circular(8),
      borderColor: Colors.white.withValues(alpha: 0.12),
      child: const Row(
        children: [
          SizedBox(
            width: 22,
            height: 22,
            child: CircularProgressIndicator(strokeWidth: 2),
          ),
          SizedBox(width: 12),
          Expanded(
            child: Text(
              'Kommunikationshalsans lokala Workspace-hydrering pagar.',
            ),
          ),
        ],
      ),
    );
  }
}

class _HealthWorkspaceError extends ConsumerWidget {
  const _HealthWorkspaceError({required this.error});

  final Object error;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final message = error is AppFailure
        ? (error as AppFailure).message
        : 'Kommunikationshalsans lokala Workspace-hydrering kunde inte genomforas.';
    return GlassCard(
      key: const ValueKey<String>('tccui-health-error'),
      borderRadius: BorderRadius.circular(8),
      borderColor: theme.colorScheme.error.withValues(alpha: 0.35),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(Icons.error_outline, color: theme.colorScheme.error),
          const SizedBox(width: 12),
          Expanded(child: Text(message)),
          const SizedBox(width: 12),
          IconButton(
            tooltip: 'Uppdatera',
            onPressed: () => _refreshHealthWorkspace(ref),
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
    );
  }
}

class _HealthSummaryCard extends StatelessWidget {
  const _HealthSummaryCard({required this.summary});

  final TccuiWorkspaceSummaryView summary;

  @override
  Widget build(BuildContext context) {
    final consumers = summary.consumers.map((id) => id.name).join(', ');
    return GlassCard(
      key: const ValueKey<String>('tccui-health-produced-summary'),
      borderRadius: BorderRadius.circular(8),
      borderColor: Colors.white.withValues(alpha: 0.12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            summary.label,
            style: Theme.of(
              context,
            ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 8),
          Text(summary.purpose),
          const SizedBox(height: 12),
          Wrap(
            spacing: 6,
            runSpacing: 6,
            children: [
              _MiniChip(label: 'Agare: ${summary.owner}'),
              _MiniChip(label: 'Konsumenter: $consumers'),
              _MiniChip(label: 'Freshness: ${summary.freshness.label}'),
              _MiniChip(label: 'Authority: ${summary.representedAuthority}'),
            ],
          ),
        ],
      ),
    );
  }
}

class _HealthEvidenceList extends StatelessWidget {
  const _HealthEvidenceList({required this.evidence});

  final List<TccuiHealthEvidenceView> evidence;

  @override
  Widget build(BuildContext context) {
    if (evidence.isEmpty) {
      return const _EmptyPanel(
        label: 'Kommunikationshalsa har ingen harledd evidens just nu.',
      );
    }
    return Column(
      key: const ValueKey<String>('tccui-health-evidence'),
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final item in evidence)
          Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: GlassCard(
              key: ValueKey<String>('tccui-health-evidence-${item.id}'),
              borderRadius: BorderRadius.circular(8),
              borderColor: Colors.white.withValues(alpha: 0.12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    item.label,
                    style: Theme.of(context).textTheme.titleSmall?.copyWith(
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                  const SizedBox(height: 8),
                  Text(item.purpose),
                  const SizedBox(height: 10),
                  Wrap(
                    spacing: 6,
                    runSpacing: 6,
                    children: [
                      _MiniChip(label: 'Kalla: ${item.sourceAuthority}'),
                      _MiniChip(label: 'Freshness: ${item.freshness.label}'),
                    ],
                  ),
                ],
              ),
            ),
          ),
      ],
    );
  }
}

class _AiWorkspace extends StatelessWidget {
  const _AiWorkspace({required this.state});

  final TccuiProjectionState state;

  @override
  Widget build(BuildContext context) {
    return _ProjectionWorkspace(
      registration: _registrationFor(
        TccuiWorkspaceId.ai,
        tccuiWorkspaceRegistry,
      ),
      state: state,
      points: const [
        'AI suggestions',
        'Draft review',
        'Teacher approval workflow',
      ],
    );
  }
}

class _ProjectionWorkspace extends StatelessWidget {
  const _ProjectionWorkspace({
    required this.registration,
    required this.state,
    required this.points,
  });

  final TccuiWorkspaceRegistration registration;
  final TccuiProjectionState state;
  final List<String> points;

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      key: ValueKey<String>('tccui-projection-${registration.id.name}'),
      borderRadius: BorderRadius.circular(8),
      borderColor: Colors.white.withValues(alpha: 0.12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _ProjectionStateBanner(state: state),
          const SizedBox(height: 14),
          for (final point in points)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 4),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Icon(Icons.radio_button_unchecked, size: 16),
                  const SizedBox(width: 8),
                  Expanded(child: Text(point)),
                ],
              ),
            ),
          const SizedBox(height: 14),
          Text('Agare: ${registration.owner}'),
        ],
      ),
    );
  }
}

class _MetricGrid extends StatelessWidget {
  const _MetricGrid({required this.metrics});

  final List<_Metric> metrics;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final columns = constraints.maxWidth >= 700 ? 4 : 2;
        final spacing = 10.0;
        final width =
            (constraints.maxWidth - spacing * (columns - 1)) / columns;
        return Wrap(
          spacing: spacing,
          runSpacing: spacing,
          children: [
            for (final metric in metrics)
              SizedBox(
                width: width,
                child: _MetricTile(metric: metric),
              ),
          ],
        );
      },
    );
  }
}

class _MetricTile extends StatelessWidget {
  const _MetricTile({required this.metric});

  final _Metric metric;

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      borderRadius: BorderRadius.circular(8),
      borderColor: Colors.white.withValues(alpha: 0.12),
      child: SizedBox(
        height: 92,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            Icon(metric.icon, size: 22),
            Text(
              metric.value,
              style: Theme.of(
                context,
              ).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w800),
            ),
            Text(metric.label, maxLines: 1, overflow: TextOverflow.ellipsis),
          ],
        ),
      ),
    );
  }
}

class _AttentionList extends ConsumerWidget {
  const _AttentionList({
    required this.title,
    required this.items,
    required this.emptyLabel,
    this.feedMode = false,
  });

  final String title;
  final List<TccuiAttentionView> items;
  final String emptyLabel;
  final bool feedMode;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return GlassCard(
      key: ValueKey<String>(
        feedMode ? 'tccui-relationship-feed' : 'tccui-attention-list',
      ),
      borderRadius: BorderRadius.circular(8),
      borderColor: Colors.white.withValues(alpha: 0.12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            title,
            style: Theme.of(
              context,
            ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 12),
          if (items.isEmpty)
            Text(emptyLabel)
          else
            for (final item in items)
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: ListTile(
                  key: ValueKey<String>('tccui-attention-${item.id}'),
                  leading: Icon(_severityIcon(item.severity)),
                  title: Text('${item.code} - ${item.severity}'),
                  subtitle: Text(
                    '${item.reasonCode}\nKalla: ${item.sourceAuthority}',
                  ),
                  isThreeLine: true,
                  trailing: IconButton(
                    tooltip: 'Fokusera',
                    onPressed: () {
                      final attention = TeacherAttentionItem(
                        attentionId: item.id,
                        severity: item.severity,
                        code: item.code,
                        learnerId: item.learnerId,
                        courseId: item.courseId,
                        lessonId: null,
                        sourceAuthority: item.sourceAuthority,
                        reasonCode: item.reasonCode,
                        messageTextId: null,
                        retryAfter: item.retryAfter,
                        evidence: const {},
                        allowedActions: const [],
                      );
                      ref
                          .read(
                            teacherCommunicationCentralControllerProvider
                                .notifier,
                          )
                          .focusAttention(attention);
                    },
                    icon: const Icon(Icons.center_focus_strong),
                  ),
                ),
              ),
        ],
      ),
    );
  }
}

class _CourseSignalList extends StatelessWidget {
  const _CourseSignalList({required this.title, required this.courses});

  final String title;
  final List<TccuiCourseView> courses;

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      borderRadius: BorderRadius.circular(8),
      borderColor: Colors.white.withValues(alpha: 0.12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            title,
            style: Theme.of(
              context,
            ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 12),
          for (final course in courses)
            ListTile(
              leading: const Icon(Icons.school_outlined),
              title: Text(course.title),
              subtitle: Text(
                '${course.learnerCount} larande - visibility ${course.visibility}',
              ),
            ),
        ],
      ),
    );
  }
}

class _ProjectionStateBanner extends StatelessWidget {
  const _ProjectionStateBanner({required this.state});

  final TccuiProjectionState state;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      key: ValueKey<String>('tccui-state-${state.kind.name}'),
      decoration: BoxDecoration(
        color: _stateColor(theme, state.kind).withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(
          color: _stateColor(theme, state.kind).withValues(alpha: 0.32),
        ),
      ),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(_stateIcon(state.kind), size: 20),
            const SizedBox(width: 8),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    state.kind.label,
                    style: theme.textTheme.titleSmall?.copyWith(
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                  const SizedBox(height: 2),
                  Text(state.description),
                  const SizedBox(height: 2),
                  Text('Auktoritet: ${state.authority}'),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _StateChip extends StatelessWidget {
  const _StateChip({required this.state});

  final TccuiProjectionState state;

  @override
  Widget build(BuildContext context) {
    return Chip(
      avatar: Icon(_stateIcon(state.kind), size: 16),
      label: Text(state.kind.label),
      visualDensity: VisualDensity.compact,
    );
  }
}

class _MiniChip extends StatelessWidget {
  const _MiniChip({required this.label});

  final String label;

  @override
  Widget build(BuildContext context) {
    return Chip(
      label: Text(label, overflow: TextOverflow.ellipsis),
      visualDensity: VisualDensity.compact,
    );
  }
}

class _EmptyPanel extends StatelessWidget {
  const _EmptyPanel({required this.label});

  final String label;

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      borderRadius: BorderRadius.circular(8),
      borderColor: Colors.white.withValues(alpha: 0.12),
      child: Row(
        children: [
          const Icon(Icons.inbox_outlined),
          const SizedBox(width: 12),
          Expanded(child: Text(label)),
        ],
      ),
    );
  }
}

class _Metric {
  const _Metric(this.label, this.value, this.icon);

  final String label;
  final String value;
  final IconData icon;
}

TccuiWorkspaceRegistration _registrationFor(
  TccuiWorkspaceId id,
  List<TccuiWorkspaceRegistration> registry,
) {
  for (final registration in registry) {
    if (registration.id == id) return registration;
  }
  return registry.first;
}

bool _blank(String? value) => value == null || value.trim().isEmpty;

IconData _workspaceIcon(TccuiWorkspaceId id) => switch (id) {
  TccuiWorkspaceId.overview => Icons.dashboard_outlined,
  TccuiWorkspaceId.relationshipFeed => Icons.dynamic_feed_outlined,
  TccuiWorkspaceId.relationships => Icons.group_outlined,
  TccuiWorkspaceId.journeys => Icons.route_outlined,
  TccuiWorkspaceId.compose => Icons.edit_note_outlined,
  TccuiWorkspaceId.campaigns => Icons.campaign_outlined,
  TccuiWorkspaceId.automations => Icons.auto_mode_outlined,
  TccuiWorkspaceId.offers => Icons.local_offer_outlined,
  TccuiWorkspaceId.scheduling => Icons.event_repeat_outlined,
  TccuiWorkspaceId.history => Icons.history_outlined,
  TccuiWorkspaceId.delivery => Icons.mark_email_read_outlined,
  TccuiWorkspaceId.health => Icons.health_and_safety_outlined,
  TccuiWorkspaceId.settings => Icons.tune_outlined,
  TccuiWorkspaceId.insights => Icons.insights_outlined,
  TccuiWorkspaceId.marketplace => Icons.storefront_outlined,
  TccuiWorkspaceId.bookings => Icons.event_available_outlined,
  TccuiWorkspaceId.sittningar => Icons.spa_outlined,
  TccuiWorkspaceId.ai => Icons.auto_awesome_outlined,
};

IconData _severityIcon(String severity) => switch (severity) {
  'blocked' => Icons.block_outlined,
  'action_needed' => Icons.flag_outlined,
  'info' => Icons.info_outline,
  _ => Icons.radio_button_unchecked,
};

IconData _stateIcon(TccuiProjectionStateKind kind) => switch (kind) {
  TccuiProjectionStateKind.available => Icons.check_circle_outline,
  TccuiProjectionStateKind.unavailable => Icons.cloud_off_outlined,
  TccuiProjectionStateKind.stale => Icons.update_disabled_outlined,
  TccuiProjectionStateKind.hiddenByPolicy => Icons.visibility_off_outlined,
  TccuiProjectionStateKind.uncertain => Icons.help_outline,
  TccuiProjectionStateKind.blocked => Icons.block_outlined,
};

Color _stateColor(ThemeData theme, TccuiProjectionStateKind kind) =>
    switch (kind) {
      TccuiProjectionStateKind.available => Colors.green,
      TccuiProjectionStateKind.unavailable => theme.colorScheme.outline,
      TccuiProjectionStateKind.stale => Colors.orange,
      TccuiProjectionStateKind.hiddenByPolicy => theme.colorScheme.outline,
      TccuiProjectionStateKind.uncertain => Colors.amber,
      TccuiProjectionStateKind.blocked => theme.colorScheme.error,
    };
