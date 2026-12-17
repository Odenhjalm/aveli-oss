import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/communication_central/application/teacher_communication_central_providers.dart';
import 'package:aveli/features/communication_central/data/teacher_communication_central_models.dart';
import 'package:aveli/features/communication_central/presentation/teacher_communication_central_page.dart';
import 'package:aveli/features/teacher_operations/application/teacher_operations_providers.dart';
import 'package:aveli/features/teacher_operations/data/teacher_operations_models.dart';

import '../features/widget_screenshots/iphone_widget_screenshot_test_helpers.dart';
import '../helpers/app_shell_test_overrides.dart';
import '../helpers/teacher_operations_fixtures.dart';

void main() {
  setUp(AveliObservability.resetForTesting);

  testWidgets('renders shell, navigation, and overview projection state', (
    tester,
  ) async {
    await _pumpCentral(tester);

    expect(
      find.byKey(const ValueKey<String>('tccui-wide-shell')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('tccui-workspace-navigation')),
      findsOneWidget,
    );
    expect(find.text('Kommunikation'), findsWidgets);
    expect(find.text('Oversikt'), findsWidgets);
    expect(find.text('Projection tillganglig'), findsWidgets);
    expect(
      find.byKey(const ValueKey<String>('tccui-overview-workspace')),
      findsOneWidget,
    );
    expect(
      find.byKey(
        const ValueKey<String>('tccui-overview-summary-relationship_summary'),
      ),
      findsOneWidget,
    );
    expect(find.text('Relationship Summary'), findsOneWidget);
    expect(find.text('Freshness: Unknown'), findsWidgets);
    expect(
      find.text('Authority: relationship_summary_authority'),
      findsOneWidget,
    );
  });

  testWidgets('renders shell while Teacher Operations is loading', (
    tester,
  ) async {
    final pending = Completer<TeacherOperationsProjection>();

    await _pumpCentral(
      tester,
      providerOverride: teacherOperationsProvider.overrideWith(
        (ref) => pending.future,
      ),
    );

    expect(
      find.byKey(const ValueKey<String>('tccui-wide-shell')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('tccui-workspace-navigation')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('tccui-nav-compose')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('tccui-overview-workspace')),
      findsOneWidget,
    );
    expect(find.text('Relationship Summary'), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('tccui-overview-loading')),
      findsNothing,
    );
    expect(find.byKey(const ValueKey<String>('tccui-loading')), findsNothing);
  });

  testWidgets('Teacher Operations failure does not block Overview', (
    tester,
  ) async {
    await _pumpCentral(
      tester,
      providerOverride: teacherOperationsProvider.overrideWith((ref) async {
        throw StateError('operations failed');
      }),
    );

    expect(
      find.byKey(const ValueKey<String>('tccui-wide-shell')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('tccui-workspace-navigation')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('tccui-overview-workspace')),
      findsOneWidget,
    );
    expect(find.text('Relationship Summary'), findsOneWidget);
    expect(find.byKey(const ValueKey<String>('tccui-error')), findsNothing);
  });

  testWidgets('Overview local loading preserves the shell', (tester) async {
    final pending = Completer<TccuiOverviewWorkspaceModel>();

    await _pumpCentral(
      tester,
      providerOverrides: [
        teacherCommunicationOverviewWorkspaceProvider.overrideWith(
          (ref) => pending.future,
        ),
      ],
    );

    expect(
      find.byKey(const ValueKey<String>('tccui-wide-shell')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('tccui-workspace-navigation')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('tccui-overview-loading')),
      findsOneWidget,
    );
    expect(find.byKey(const ValueKey<String>('tccui-loading')), findsNothing);
  });

  testWidgets('Overview empty state remains local to Overview', (tester) async {
    await _pumpCentral(
      tester,
      providerOverrides: [
        teacherCommunicationOverviewWorkspaceProvider.overrideWith(
          (ref) async => const TccuiOverviewWorkspaceModel(
            sourceAuthority: 'workspace_summary_authority_contract',
            projectionVersion: 'canonical_workspace_summary_layer_empty',
            state: TccuiProjectionState.overviewSummaryAvailable,
            summaries: <TccuiWorkspaceSummaryView>[],
          ),
        ),
      ],
    );

    expect(
      find.byKey(const ValueKey<String>('tccui-wide-shell')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('tccui-overview-empty')),
      findsOneWidget,
    );
    expect(find.byKey(const ValueKey<String>('tccui-error')), findsNothing);
  });

  testWidgets('Overview hydration failure is local to Overview', (
    tester,
  ) async {
    await _pumpCentral(
      tester,
      providerOverrides: [
        teacherCommunicationOverviewWorkspaceProvider.overrideWith((ref) async {
          throw StateError('overview failed');
        }),
      ],
    );

    expect(
      find.byKey(const ValueKey<String>('tccui-wide-shell')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('tccui-workspace-navigation')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('tccui-overview-error')),
      findsOneWidget,
    );
    expect(find.byKey(const ValueKey<String>('tccui-error')), findsNothing);
  });

  testWidgets('Overview renders absent Summary without blocking the shell', (
    tester,
  ) async {
    final relationshipSummary = TccuiWorkspaceSummaryLayer
        .canonical
        .summaries
        .first
        .copyWith(freshness: TccuiSummaryFreshness.absent);

    await _pumpCentral(
      tester,
      providerOverrides: [
        teacherCommunicationSummaryLayerProvider.overrideWith(
          (ref) async => TccuiWorkspaceSummaryLayer(
            sourceAuthority: 'workspace_summary_authority_contract',
            projectionVersion: 'canonical_workspace_summary_layer_absent',
            summaries: [relationshipSummary],
          ),
        ),
      ],
    );

    expect(
      find.byKey(const ValueKey<String>('tccui-wide-shell')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('tccui-overview-workspace')),
      findsOneWidget,
    );
    expect(find.text('Freshness: Absent'), findsOneWidget);
    expect(find.text('Projection inaktuell'), findsWidgets);
    expect(find.byKey(const ValueKey<String>('tccui-error')), findsNothing);
  });

  testWidgets(
    'Communication Health renders while Teacher Operations is loading',
    (tester) async {
      final pending = Completer<TeacherOperationsProjection>();

      await _pumpCentral(
        tester,
        providerOverride: teacherOperationsProvider.overrideWith(
          (ref) => pending.future,
        ),
      );

      await tester.tap(find.byKey(const ValueKey<String>('tccui-nav-health')));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 20));

      expect(
        find.byKey(const ValueKey<String>('tccui-wide-shell')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('tccui-health-workspace')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('tccui-health-produced-summary')),
        findsOneWidget,
      );
      expect(find.text('Communication Health Summary'), findsWidgets);
      expect(find.text('Agare: Communication Health'), findsOneWidget);
      expect(find.byKey(const ValueKey<String>('tccui-loading')), findsNothing);
    },
  );

  testWidgets('Communication Health hydration failure is local to Health', (
    tester,
  ) async {
    await _pumpCentral(
      tester,
      providerOverrides: [
        teacherCommunicationHealthWorkspaceProvider.overrideWith((ref) async {
          throw StateError('health failed');
        }),
      ],
    );

    await tester.tap(find.byKey(const ValueKey<String>('tccui-nav-health')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 20));

    expect(
      find.byKey(const ValueKey<String>('tccui-wide-shell')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('tccui-workspace-navigation')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('tccui-health-error')),
      findsOneWidget,
    );
    expect(find.byKey(const ValueKey<String>('tccui-error')), findsNothing);
  });

  testWidgets('Communication Health absence degrades locally', (tester) async {
    await _pumpCentral(
      tester,
      providerOverrides: [
        teacherCommunicationHealthWorkspaceProvider.overrideWith(
          (ref) async => TccuiCommunicationHealthWorkspaceModel.fromFreshness(
            freshness: TccuiSummaryFreshness.absent,
            evidence: const <TccuiHealthEvidenceView>[],
          ),
        ),
      ],
    );

    await tester.tap(find.byKey(const ValueKey<String>('tccui-nav-health')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 20));

    expect(
      find.byKey(const ValueKey<String>('tccui-health-workspace')),
      findsOneWidget,
    );
    expect(find.text('Freshness: Absent'), findsOneWidget);
    expect(find.text('Projection inaktuell'), findsWidgets);
    expect(find.byKey(const ValueKey<String>('tccui-error')), findsNothing);
  });

  testWidgets(
    'non-Overview workspace renders without Teacher Operations data',
    (tester) async {
      await _pumpCentral(
        tester,
        providerOverride: teacherOperationsProvider.overrideWith((ref) async {
          throw StateError('operations failed');
        }),
      );

      await tester.tap(find.byKey(const ValueKey<String>('tccui-nav-compose')));
      await tester.pumpAndSettle();

      expect(
        find.byKey(const ValueKey<String>('tccui-adopted-workspace-compose')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('tccui-teacher-operations-error')),
        findsNothing,
      );
      expect(find.text('Delegerade handlingar'), findsOneWidget);
      expect(find.text('Skapa kommunikationsintent'), findsOneWidget);
    },
  );

  testWidgets('emits Slice A page mount and provider startup evidence', (
    tester,
  ) async {
    await _pumpCentral(tester);

    final events =
        AveliObservability.eventsSnapshot(category: ObservabilityCategory.api)
            .where(
              (event) => event['event_name'].toString().startsWith('tccui.'),
            )
            .toList(growable: false);
    final eventNames = events.map((event) => event['event_name']).toList();
    expect(eventNames, contains('tccui.feature_mount_start'));
    expect(eventNames, contains('tccui.feature_mount_complete'));
    expect(eventNames, contains('tccui.provider_resolution_start'));
    expect(eventNames, contains('tccui.provider_resolution_complete'));

    final mountData = _eventData(
      events.singleWhere(
        (event) => event['event_name'] == 'tccui.feature_mount_complete',
      ),
    );
    final featureAttemptId = mountData['feature_attempt_id'];
    expect(mountData['feature_id'], 'teacher_communication_central');
    expect(featureAttemptId, isA<String>());
    expect(mountData['result'], 'mounted');

    final providerCompleteEvents = events
        .where(
          (event) =>
              event['event_name'] == 'tccui.provider_resolution_complete',
        )
        .map(_eventData)
        .toList(growable: false);
    expect(
      providerCompleteEvents.any((data) => data['result'] == 'ready'),
      isTrue,
    );
    expect(
      providerCompleteEvents.every(
        (data) => data['feature_attempt_id'] == featureAttemptId,
      ),
      isTrue,
    );
  });

  testWidgets('adopted workspace navigation stays local between workspaces', (
    tester,
  ) async {
    await _pumpCentral(tester);

    await tester.tap(
      find.byKey(const ValueKey<String>('tccui-nav-relationships')),
    );
    await tester.pumpAndSettle();

    expect(
      find.byKey(
        const ValueKey<String>('tccui-adopted-workspace-relationships'),
      ),
      findsOneWidget,
    );
    expect(
      find.byKey(
        const ValueKey<String>('tccui-produced-summary-relationship_summary'),
      ),
      findsOneWidget,
    );

    await tester.tap(find.byKey(const ValueKey<String>('tccui-nav-compose')));
    await tester.pumpAndSettle();

    expect(
      find.byKey(const ValueKey<String>('tccui-adopted-workspace-compose')),
      findsOneWidget,
    );
    expect(find.text('Delegerade handlingar'), findsOneWidget);
    expect(find.byKey(const ValueKey<String>('tccui-loading')), findsNothing);
  });

  testWidgets('compose stays blocked and does not activate communication', (
    tester,
  ) async {
    await _pumpCentral(tester);

    await tester.tap(find.byKey(const ValueKey<String>('tccui-nav-compose')));
    await tester.pumpAndSettle();

    expect(
      find.byKey(const ValueKey<String>('tccui-adopted-workspace-compose')),
      findsOneWidget,
    );
    expect(find.text('Skapa kommunikationsintent'), findsOneWidget);
    expect(find.text('Skicka'), findsNothing);
    final delegatedActions = tester.widgetList<ListTile>(
      find.descendant(
        of: find.byKey(const ValueKey<String>('tccui-delegated-actions')),
        matching: find.byType(ListTile),
      ),
    );
    expect(delegatedActions, isNotEmpty);
  });

  testWidgets('manual refresh invalidates Overview workspace hydration', (
    tester,
  ) async {
    var fetchCount = 0;
    await _pumpCentral(
      tester,
      providerOverrides: [
        teacherCommunicationOverviewWorkspaceProvider.overrideWith((ref) async {
          fetchCount += 1;
          return TccuiOverviewWorkspaceModel.canonical;
        }),
      ],
    );
    expect(fetchCount, 1);

    await tester.tap(find.byTooltip('Uppdatera').first);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 20));

    expect(fetchCount, greaterThanOrEqualTo(2));
  });

  testWidgets('manual refresh invalidates Health workspace hydration', (
    tester,
  ) async {
    var fetchCount = 0;
    await _pumpCentral(
      tester,
      providerOverrides: [
        teacherCommunicationHealthWorkspaceProvider.overrideWith((ref) async {
          fetchCount += 1;
          return TccuiCommunicationHealthWorkspaceModel.canonical;
        }),
      ],
    );

    await tester.tap(find.byKey(const ValueKey<String>('tccui-nav-health')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 20));
    expect(fetchCount, 1);

    await tester.tap(find.byTooltip('Uppdatera').first);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 20));

    expect(fetchCount, greaterThanOrEqualTo(2));
  });

  testWidgets('manual refresh invalidates adopted workspace hydration', (
    tester,
  ) async {
    var fetchCount = 0;
    await _pumpCentral(
      tester,
      providerOverrides: [
        teacherCommunicationAdoptedWorkspaceProvider.overrideWith((
          ref,
          workspace,
        ) async {
          if (workspace == TccuiWorkspaceId.relationships) {
            fetchCount += 1;
          }
          return TccuiAdoptedWorkspaceModel.canonical(workspace);
        }),
      ],
    );

    await tester.tap(
      find.byKey(const ValueKey<String>('tccui-nav-relationships')),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 20));
    expect(fetchCount, 1);

    await tester.tap(find.byTooltip('Uppdatera').first);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 20));

    expect(fetchCount, greaterThanOrEqualTo(2));
  });
}

Future<void> _pumpCentral(
  WidgetTester tester, {
  Override? providerOverride,
  List<Override> providerOverrides = const [],
}) async {
  await tester.binding.setSurfaceSize(const Size(1200, 1600));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        ...appShellRenderInputOverrides(),
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'https://api.test',
            subscriptionsEnabled: false,
          ),
        ),
        authControllerProvider.overrideWith(
          (ref) => TestAuthController(
            profile: testProfile(displayName: 'Teacher'),
            entryState: _teacherEntryState,
          ),
        ),
        providerOverride ??
            teacherOperationsProvider.overrideWith(
              (ref) async => TeacherOperationsProjection.fromJson(
                sampleTeacherOperationsPayload(),
              ),
            ),
        ...providerOverrides,
      ],
      child: const MaterialApp(home: TeacherCommunicationCentralPage()),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 20));
}

const EntryState _teacherEntryState = EntryState(
  canEnterApp: true,
  onboardingState: EntryOnboardingState.completed,
  onboardingCompleted: true,
  membershipActive: true,
  needsOnboarding: false,
  needsPayment: false,
  role: 'teacher',
);

Map<String, Object?> _eventData(Map<String, Object?> event) {
  return Map<String, Object?>.from(event['data']! as Map);
}
