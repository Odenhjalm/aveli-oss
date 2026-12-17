import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/features/communication_central/data/teacher_communication_central_models.dart';
import 'package:aveli/features/teacher_operations/application/teacher_operations_observability_providers.dart';
import 'package:aveli/features/teacher_operations/data/teacher_operations_observability.dart';
import 'package:aveli/features/teacher_operations/data/teacher_operations_models.dart';

final teacherCommunicationCentralWorkspaceRegistryProvider =
    Provider<List<TccuiWorkspaceRegistration>>((ref) {
      return tccuiWorkspaceRegistry;
    });

final teacherCommunicationCentralControllerProvider =
    NotifierProvider<TeacherCommunicationCentralController, TccuiRuntimeState>(
      TeacherCommunicationCentralController.new,
    );

final teacherCommunicationCentralViewModelProvider =
    Provider<AsyncValue<TeacherCommunicationCentralViewModel>>(
      (ref) {
        final observability = ref.watch(
          teacherOperationsObservabilityContextProvider,
        );
        emitTeacherOperationsStartupEvent(
          context: observability,
          eventName: 'tccui.provider_resolution_start',
          boundaryId: 'provider_resolution',
          stage: 'provider_resolution',
          owner: 'teacher_communication_central_view_model_provider',
          result: 'start',
          outcome: 'start',
          data: const <String, Object?>{
            'provider_id': 'teacher_communication_central_view_model_provider',
            'dependency_count': 2,
          },
        );
        final runtime = ref.watch(
          teacherCommunicationCentralControllerProvider,
        );
        final registry = ref.watch(
          teacherCommunicationCentralWorkspaceRegistryProvider,
        );
        emitTeacherOperationsStartupEvent(
          context: observability,
          eventName: 'tccui.provider_resolution_complete',
          boundaryId: 'provider_resolution',
          stage: 'provider_resolution',
          owner: 'teacher_communication_central_view_model_provider',
          result: 'ready',
          outcome: 'complete',
          data: const <String, Object?>{
            'provider_id': 'teacher_communication_central_view_model_provider',
            'dependency_count': 2,
            'dependency_state': 'ready',
            'startup_contract': 'workspace_registry_shell',
          },
        );
        return AsyncValue.data(
          TeacherCommunicationCentralViewModel.shell(
            runtime: runtime,
            registry: registry,
          ),
        );
      },
      dependencies: [
        teacherCommunicationCentralControllerProvider,
        teacherCommunicationCentralWorkspaceRegistryProvider,
        teacherOperationsObservabilityContextProvider,
      ],
    );

final teacherCommunicationSummaryLayerProvider =
    AutoDisposeFutureProvider<TccuiWorkspaceSummaryLayer>((ref) async {
      return TccuiWorkspaceSummaryLayer.canonical;
    });

final teacherCommunicationOverviewWorkspaceProvider =
    AutoDisposeFutureProvider<TccuiOverviewWorkspaceModel>((ref) async {
      final summaryLayer = await ref.watch(
        teacherCommunicationSummaryLayerProvider.future,
      );
      return TccuiOverviewWorkspaceModel.fromSummaryLayer(summaryLayer);
    });

final teacherCommunicationHealthWorkspaceProvider =
    AutoDisposeFutureProvider<TccuiCommunicationHealthWorkspaceModel>((
      ref,
    ) async {
      return TccuiCommunicationHealthWorkspaceModel.canonical;
    });

final teacherCommunicationAdoptedWorkspaceProvider =
    AutoDisposeFutureProviderFamily<
      TccuiAdoptedWorkspaceModel,
      TccuiWorkspaceId
    >((ref, workspace) async {
      return TccuiAdoptedWorkspaceModel.canonical(workspace);
    });

final teacherCommunicationRuntimeCommandGatewayProvider =
    Provider<TccuiRuntimeCommandGateway>((ref) {
      final registry = ref.watch(
        teacherCommunicationCentralWorkspaceRegistryProvider,
      );
      return TccuiRuntimeCommandGateway(registry: registry);
    });

final teacherCommunicationRuntimeFreshnessProvider =
    Provider<TccuiRuntimeFreshnessPropagation>((ref) {
      return TccuiRuntimeFreshnessPropagation.fromSummaryLayer(
        TccuiWorkspaceSummaryLayer.canonical,
      );
    });

final teacherCommunicationRuntimeObservabilityProvider =
    Provider<TccuiRuntimeObservabilityReport>((ref) {
      final registry = ref.watch(
        teacherCommunicationCentralWorkspaceRegistryProvider,
      );
      final gateway = ref.watch(
        teacherCommunicationRuntimeCommandGatewayProvider,
      );
      final freshness = ref.watch(teacherCommunicationRuntimeFreshnessProvider);
      return TccuiRuntimeObservabilityReport.canonical(
        gateway: gateway,
        freshness: freshness,
        registry: registry,
      );
    });

final teacherCommunicationRuntimeDarkReadProvider =
    Provider<TccuiRuntimeDarkReadReport>((ref) {
      return TccuiRuntimeDarkReadReport.canonical;
    });

final teacherCommunicationRuntimeCompatibilityProvider =
    Provider<TccuiRuntimeCompatibilityState>((ref) {
      return TccuiRuntimeCompatibilityState.canonical;
    });

final teacherCommunicationRuntimeCutoverProvider =
    Provider<TccuiRuntimeCutoverReadiness>((ref) {
      return TccuiRuntimeCutoverReadiness.canonical(
        darkRead: ref.watch(teacherCommunicationRuntimeDarkReadProvider),
        compatibility: ref.watch(
          teacherCommunicationRuntimeCompatibilityProvider,
        ),
      );
    });

final teacherCommunicationRuntimeRetirementProvider =
    Provider<TccuiRuntimeRetirementState>((ref) {
      return TccuiRuntimeRetirementState.fromCutover(
        ref.watch(teacherCommunicationRuntimeCutoverProvider),
      );
    });

final teacherCommunicationRuntimeIntegrationProvider =
    Provider<TccuiRuntimeIntegrationState>((ref) {
      final registry = ref.watch(
        teacherCommunicationCentralWorkspaceRegistryProvider,
      );
      return TccuiRuntimeIntegrationState.canonical(registry: registry);
    });

class TeacherCommunicationCentralController
    extends Notifier<TccuiRuntimeState> {
  @override
  TccuiRuntimeState build() => const TccuiRuntimeState.initial();

  void selectWorkspace(TccuiWorkspaceId workspace) {
    state = state.copyWith(activeWorkspace: workspace);
  }

  void focusLearner(TeacherLearnerRow learner, {TccuiWorkspaceId? open}) {
    state = state.copyWith(
      activeWorkspace: open,
      context: state.context.focusLearner(learner),
    );
  }

  void focusAttention(
    TeacherAttentionItem attention, {
    TccuiWorkspaceId? open,
  }) {
    state = state.copyWith(
      activeWorkspace: open,
      context: state.context.focusAttention(attention),
    );
  }

  void setContext(TccuiOperationalContext context, {TccuiWorkspaceId? open}) {
    state = state.copyWith(activeWorkspace: open, context: context);
  }

  void clearContext() {
    state = state.copyWith(context: const TccuiOperationalContext.empty());
  }

  TccuiRuntimeCommandDecision revalidateCommand({
    required TccuiWorkspaceId workspace,
    required String actionId,
    TccuiRuntimeFreshnessCondition freshness =
        TccuiRuntimeFreshnessCondition.unknown,
  }) {
    return ref
        .read(teacherCommunicationRuntimeCommandGatewayProvider)
        .revalidateCommand(
          workspace: workspace,
          actionId: actionId,
          freshness: freshness,
        );
  }
}
