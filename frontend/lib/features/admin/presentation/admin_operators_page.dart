import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/admin/application/admin_observatorium_provider.dart';
import 'package:aveli/features/admin/data/canonical_admin_view.dart';
import 'package:aveli/features/admin/data/operator_workload_registry.dart';
import 'package:aveli/features/admin/presentation/admin_shell.dart';
import 'package:aveli/shared/widgets/glass_card.dart';

class AdminOperatorsPage extends ConsumerWidget {
  const AdminOperatorsPage({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final registry = ref.watch(operatorWorkloadRegistryProvider);

    return AdminShell(
      activeDestination: AdminShellDestination.operators,
      title: 'Operators',
      subtitle: 'Observatory workload registry',
      statusChipLabel: registry.isLoading
          ? 'Operator registry loading'
          : registry.hasError
          ? 'Operator registry degraded'
          : 'Operator registry online',
      isNominal: registry.hasValue && !registry.hasError,
      headerTrailing: IconButton(
        tooltip: 'Refresh operator registry',
        onPressed: () => ref.invalidate(operatorWorkloadRegistryProvider),
        icon: const Icon(Icons.refresh_rounded, color: Colors.white),
      ),
      child: registry.when(
        loading: () => const _OperatorRegistryLoading(),
        error: (error, stackTrace) => _OperatorRegistryError(
          message: error.toString(),
          onRetry: () => ref.invalidate(operatorWorkloadRegistryProvider),
        ),
        data: (registry) => _OperatorRegistryBody(
          registry: registry,
          selectedWorkloadId: _selectedWorkloadId(context),
          routeParameters: _operatorRouteParameters(context),
        ),
      ),
    );
  }
}

class _OperatorRegistryBody extends StatelessWidget {
  const _OperatorRegistryBody({
    required this.registry,
    required this.selectedWorkloadId,
    required this.routeParameters,
  });

  final OperatorWorkloadRegistry registry;
  final String? selectedWorkloadId;
  final Map<String, String> routeParameters;

  @override
  Widget build(BuildContext context) {
    final selected =
        registry.workloadById(selectedWorkloadId ?? '') ??
        (registry.workloads.isNotEmpty ? registry.workloads.first : null);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _OperatorStatusPanel(registry: registry),
        const SizedBox(height: 16),
        LayoutBuilder(
          builder: (context, constraints) {
            final wide = constraints.maxWidth >= 1080;
            final listWidth = wide ? 360.0 : constraints.maxWidth;
            final detailWidth = wide
                ? constraints.maxWidth - listWidth - 16
                : constraints.maxWidth;
            final list = SizedBox(
              width: listWidth,
              child: _OperatorWorkloadList(
                workloads: registry.workloads,
                selectedWorkloadId: selected?.workloadId,
                routeParameters: routeParameters,
              ),
            );
            final detail = SizedBox(
              width: detailWidth,
              child: selected == null
                  ? const _OperatorEmptyState()
                  : _OperatorDetailStack(
                      workload: selected,
                      panels: registry.panelRegistry.panelsFor(
                        selected.workloadId,
                      ),
                      routeParameters: routeParameters,
                    ),
            );
            if (!wide) {
              return Column(
                children: [list, const SizedBox(height: 16), detail],
              );
            }
            return Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [list, const SizedBox(width: 16), detail],
            );
          },
        ),
      ],
    );
  }
}

class _OperatorDetailStack extends StatelessWidget {
  const _OperatorDetailStack({
    required this.workload,
    required this.panels,
    required this.routeParameters,
  });

  final OperatorWorkloadDescriptor workload;
  final List<OperatorPanelDescriptor> panels;
  final Map<String, String> routeParameters;

  @override
  Widget build(BuildContext context) {
    final visiblePanels = panels
        .where((panel) => _shouldRenderPanel(workload, panel, routeParameters))
        .toList(growable: false);
    if (visiblePanels.isEmpty) {
      return const _OperatorEmptyState();
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final panel in visiblePanels) ...[
          _OperatorDescriptorPanel(
            workload: workload,
            panel: panel,
            routeParameters: routeParameters,
          ),
          if (panel != visiblePanels.last) const SizedBox(height: 16),
        ],
      ],
    );
  }
}

class _OperatorStatusPanel extends StatelessWidget {
  const _OperatorStatusPanel({required this.registry});

  final OperatorWorkloadRegistry registry;

  @override
  Widget build(BuildContext context) {
    return _OperatorPanel(
      key: const ValueKey<String>('operator-status-panel'),
      title: 'Operator Status',
      icon: Icons.monitor_heart_outlined,
      accent: const Color(0xFF8DE39D),
      children: [
        _InfoLine(label: 'schema_version', value: registry.schemaVersion),
        _InfoLine(label: 'authority_note', value: registry.authorityNote),
        _InfoLine(
          label: 'observatory_runtime_note',
          value: registry.observatoryRuntimeNote,
        ),
        _InfoLine(
          label: 'mutation_authority_note',
          value: registry.mutationAuthorityNote,
        ),
        _InfoLine(
          label: 'workload_count',
          value: '${registry.workloads.length}',
        ),
      ],
    );
  }
}

class _OperatorWorkloadList extends StatelessWidget {
  const _OperatorWorkloadList({
    required this.workloads,
    required this.selectedWorkloadId,
    required this.routeParameters,
  });

  final List<OperatorWorkloadDescriptor> workloads;
  final String? selectedWorkloadId;
  final Map<String, String> routeParameters;

  @override
  Widget build(BuildContext context) {
    return _OperatorPanel(
      key: const ValueKey<String>('operator-workload-list'),
      title: 'Observatory Operators',
      icon: Icons.account_tree_outlined,
      accent: const Color(0xFF82C8FF),
      children: [
        for (final workload in workloads)
          _OperatorListButton(
            workload: workload,
            selected: workload.workloadId == selectedWorkloadId,
            routeParameters: routeParameters,
          ),
      ],
    );
  }
}

class _OperatorListButton extends StatelessWidget {
  const _OperatorListButton({
    required this.workload,
    required this.selected,
    required this.routeParameters,
  });

  final OperatorWorkloadDescriptor workload;
  final bool selected;
  final Map<String, String> routeParameters;

  @override
  Widget build(BuildContext context) {
    final accent = selected ? const Color(0xFF82C8FF) : Colors.white;
    final workloadId = workload.workloadId ?? '';
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Material(
        color: accent.withValues(alpha: selected ? 0.16 : 0.06),
        borderRadius: BorderRadius.circular(8),
        child: InkWell(
          borderRadius: BorderRadius.circular(8),
          onTap: workloadId.isEmpty
              ? null
              : () {
                  final queryParameters = Map<String, String>.from(
                    routeParameters,
                  )..['workload_id'] = workloadId;
                  context.go(
                    Uri(
                      path: RoutePath.adminOperators,
                      queryParameters: queryParameters,
                    ).toString(),
                  );
                },
          child: Padding(
            padding: const EdgeInsets.all(14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  workload.label ?? 'Unknown operator',
                  style: Theme.of(context).textTheme.titleSmall?.copyWith(
                    color: Colors.white,
                    fontWeight: FontWeight.w800,
                  ),
                ),
                const SizedBox(height: 6),
                Text(
                  '${workload.domain ?? 'unknown'} / ${workload.status ?? 'unknown'}',
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                    color: Colors.white.withValues(alpha: 0.72),
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _OperatorDescriptorPanel extends StatelessWidget {
  const _OperatorDescriptorPanel({
    required this.workload,
    required this.panel,
    required this.routeParameters,
  });

  final OperatorWorkloadDescriptor workload;
  final OperatorPanelDescriptor panel;
  final Map<String, String> routeParameters;

  @override
  Widget build(BuildContext context) {
    final routeResolution = _resolvePanelRoute(panel, routeParameters);
    final disabledReasons = _panelDisabledReasons(
      workload,
      panel,
      routeParameters,
    );
    final enabled = disabledReasons.isEmpty;
    final canFetchRoute =
        enabled &&
        routeResolution.resolvedPath != null &&
        panel.dataSource.kind == 'route' &&
        panel.dataSource.method?.toUpperCase() == 'GET';
    final children = [
      if (!enabled) ...[
        _InfoLine(label: 'panel_state', value: 'disabled_reference_only'),
        _InfoLine(label: 'disabled_reason', value: disabledReasons.join('; ')),
        if (panel.emptyState != null)
          _InfoLine(label: 'empty_state', value: panel.emptyState),
      ],
      ..._panelInfoLines(workload, panel),
      _InfoLine(label: 'panel_id', value: panel.panelId),
      _InfoLine(label: 'panel_type', value: panel.panelType),
      _InfoLine(label: 'authority_note', value: panel.authorityNote),
      _InfoLine(label: 'redaction_policy', value: panel.redactionPolicy),
      if (canFetchRoute)
        _OperatorRouteEvidence(
          panel: panel,
          resolvedRoute: routeResolution.resolvedPath!,
        ),
    ];

    return _OperatorPanel(
      key: ValueKey<String>(_panelKey(panel)),
      title: panel.label ?? panel.panelType ?? 'Operator Panel',
      icon: _panelIcon(panel.panelType),
      accent: _panelAccent(panel.panelType),
      children: children,
    );
  }
}

class _OperatorPanel extends StatelessWidget {
  const _OperatorPanel({
    super.key,
    required this.title,
    required this.icon,
    required this.accent,
    required this.children,
  });

  final String title;
  final IconData icon;
  final Color accent;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      padding: const EdgeInsets.all(22),
      opacity: 0.14,
      borderColor: accent.withValues(alpha: 0.26),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(icon, color: accent, size: 19),
              const SizedBox(width: 10),
              Expanded(
                child: Text(
                  title,
                  style: Theme.of(context).textTheme.titleLarge?.copyWith(
                    color: Colors.white,
                    fontWeight: FontWeight.w800,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 16),
          ...children,
        ],
      ),
    );
  }
}

class _InfoLine extends StatelessWidget {
  const _InfoLine({required this.label, required this.value});

  final String label;
  final String? value;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            label,
            style: Theme.of(context).textTheme.labelMedium?.copyWith(
              color: Colors.white.withValues(alpha: 0.56),
              fontWeight: FontWeight.w800,
            ),
          ),
          const SizedBox(height: 3),
          SelectableText(
            value == null || value!.isEmpty ? 'not mounted' : value!,
            style: Theme.of(context).textTheme.bodyMedium?.copyWith(
              color: Colors.white.withValues(alpha: 0.9),
              fontWeight: FontWeight.w600,
            ),
          ),
        ],
      ),
    );
  }
}

class _PanelSectionHeading extends StatelessWidget {
  const _PanelSectionHeading(this.label);

  final String label;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(top: 4, bottom: 10),
      child: Text(
        label,
        style: Theme.of(context).textTheme.titleSmall?.copyWith(
          color: Colors.white.withValues(alpha: 0.92),
          fontWeight: FontWeight.w800,
        ),
      ),
    );
  }
}

class _OperatorRouteEvidence extends ConsumerWidget {
  const _OperatorRouteEvidence({
    required this.panel,
    required this.resolvedRoute,
  });

  final OperatorPanelDescriptor panel;
  final String resolvedRoute;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final evidence = ref.watch(operatorPanelRouteProvider(resolvedRoute));
    return evidence.when(
      loading: () => const _InfoLine(label: 'evidence_state', value: 'loading'),
      error: (error, stackTrace) =>
          _InfoLine(label: 'evidence_error', value: error.toString()),
      data: (payload) {
        if (payload.isEmpty) {
          return _InfoLine(label: 'empty_state', value: panel.emptyState);
        }
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: _routeEvidenceLines(panel, resolvedRoute, payload),
        );
      },
    );
  }
}

class _OperatorRegistryLoading extends StatelessWidget {
  const _OperatorRegistryLoading();

  @override
  Widget build(BuildContext context) {
    return const Center(child: CircularProgressIndicator(color: Colors.white));
  }
}

class _OperatorRegistryError extends StatelessWidget {
  const _OperatorRegistryError({required this.message, required this.onRetry});

  final String message;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    return _OperatorPanel(
      title: 'Operator Status',
      icon: Icons.error_outline,
      accent: const Color(0xFFFF8C8C),
      children: [
        _InfoLine(label: 'error', value: message),
        Align(
          alignment: Alignment.centerLeft,
          child: TextButton.icon(
            onPressed: onRetry,
            icon: const Icon(Icons.refresh_rounded),
            label: const Text('Retry'),
          ),
        ),
      ],
    );
  }
}

class _OperatorEmptyState extends StatelessWidget {
  const _OperatorEmptyState();

  @override
  Widget build(BuildContext context) {
    return const _OperatorPanel(
      title: 'Operator Detail',
      icon: Icons.info_outline,
      accent: Color(0xFF82C8FF),
      children: [_InfoLine(label: 'workloads', value: 'none')],
    );
  }
}

String? _selectedWorkloadId(BuildContext context) {
  return GoRouterState.of(context).uri.queryParameters['workload_id'];
}

Map<String, String> _operatorRouteParameters(BuildContext context) {
  return Map<String, String>.from(
    GoRouterState.of(context).uri.queryParameters,
  );
}

class _ResolvedPanelRoute {
  const _ResolvedPanelRoute({
    required this.resolvedPath,
    required this.missingParams,
    required this.disabledReason,
  });

  final String? resolvedPath;
  final List<String> missingParams;
  final String? disabledReason;
}

final RegExp _routePlaceholderPattern = RegExp(r'\{([A-Za-z0-9_]+)\}');

_ResolvedPanelRoute _resolvePanelRoute(
  OperatorPanelDescriptor panel,
  Map<String, String> routeParameters,
) {
  if (panel.dataSource.kind != 'route') {
    return const _ResolvedPanelRoute(
      resolvedPath: null,
      missingParams: <String>[],
      disabledReason: null,
    );
  }

  final template = panel.dataSource.routeTemplate?.trim();
  if (template == null || template.isEmpty) {
    return const _ResolvedPanelRoute(
      resolvedPath: null,
      missingParams: <String>[],
      disabledReason: 'route template is not mounted',
    );
  }
  final unsafeTemplateReason = _unsafeRouteReason(template);
  if (unsafeTemplateReason != null) {
    return _ResolvedPanelRoute(
      resolvedPath: null,
      missingParams: const <String>[],
      disabledReason: unsafeTemplateReason,
    );
  }

  final placeholders = _routePlaceholderPattern
      .allMatches(template)
      .map((match) => match.group(1))
      .whereType<String>();
  final requiredParams = <String>{
    ...panel.dataSource.requiredParams,
    ...placeholders,
  }.where((param) => param.trim().isNotEmpty).toList(growable: false);
  final missingParams = requiredParams
      .where((param) => (routeParameters[param]?.trim().isEmpty ?? true))
      .toList(growable: false);
  if (missingParams.isNotEmpty) {
    return _ResolvedPanelRoute(
      resolvedPath: null,
      missingParams: missingParams,
      disabledReason: null,
    );
  }

  var resolvedPath = template;
  for (final param in requiredParams) {
    final value = routeParameters[param]!.trim();
    resolvedPath = resolvedPath.replaceAll(
      '{$param}',
      Uri.encodeComponent(value),
    );
  }
  if (_routePlaceholderPattern.hasMatch(resolvedPath)) {
    return const _ResolvedPanelRoute(
      resolvedPath: null,
      missingParams: <String>[],
      disabledReason: 'route template has unresolved params',
    );
  }
  final unsafeResolvedReason = _unsafeRouteReason(resolvedPath);
  if (unsafeResolvedReason != null) {
    return _ResolvedPanelRoute(
      resolvedPath: null,
      missingParams: const <String>[],
      disabledReason: unsafeResolvedReason,
    );
  }

  return _ResolvedPanelRoute(
    resolvedPath: resolvedPath,
    missingParams: const <String>[],
    disabledReason: null,
  );
}

String? _unsafeRouteReason(String routePath) {
  if (!routePath.startsWith('/')) return 'route must be relative to API root';
  if (routePath.startsWith('//')) return 'network-path routes are disabled';
  if (routePath.contains('://')) return 'absolute routes are disabled';
  if (routePath.contains('\\')) return 'unsafe route separators are disabled';
  if (routePath.contains('/../') || routePath.endsWith('/..')) {
    return 'route traversal is disabled';
  }
  return null;
}

String _bool(bool value) => value ? 'true' : 'false';

bool _shouldRenderPanel(
  OperatorWorkloadDescriptor workload,
  OperatorPanelDescriptor panel,
  Map<String, String> routeParameters,
) {
  final disabled = _panelDisabledReasons(
    workload,
    panel,
    routeParameters,
  ).isNotEmpty;
  return !(disabled && panel.visibilityPolicy == 'hide_when_unavailable');
}

List<String> _panelDisabledReasons(
  OperatorWorkloadDescriptor workload,
  OperatorPanelDescriptor panel,
  Map<String, String> routeParameters,
) {
  final reasons = <String>[];
  final missingModes = panel.requiredModes
      .where((mode) => !workload.supportedModes.contains(mode))
      .toList(growable: false);
  if (missingModes.isNotEmpty) {
    reasons.add('missing required modes: ${missingModes.join(', ')}');
  }
  final missingCapabilities = panel.requiredCapabilities
      .where((capability) => !_capabilitySupported(workload, capability))
      .toList(growable: false);
  if (missingCapabilities.isNotEmpty) {
    reasons.add(
      'missing required capabilities: ${missingCapabilities.join(', ')}',
    );
  }
  final method = panel.dataSource.method?.toUpperCase();
  if (method != null && method != 'GET') {
    reasons.add('non-GET data source is reference-only');
  }
  final routeResolution = _resolvePanelRoute(panel, routeParameters);
  if (routeResolution.missingParams.isNotEmpty) {
    reasons.add('missing params: ${routeResolution.missingParams.join(', ')}');
  }
  if (routeResolution.disabledReason != null) {
    reasons.add(routeResolution.disabledReason!);
  }
  if ((reasons.isNotEmpty ||
          panel.visibilityPolicy == 'disabled_reference_only') &&
      panel.disabledReason != null &&
      panel.disabledReason!.isNotEmpty) {
    reasons.add(panel.disabledReason!);
  }
  return reasons;
}

bool _capabilitySupported(
  OperatorWorkloadDescriptor workload,
  String capability,
) {
  switch (capability) {
    case 'dry_run_supported':
      return workload.dryRunSupported;
    case 'execute_supported':
      return workload.executeSupported;
    case 'evidence_supported':
      return workload.evidenceSupported;
    case 'audit_supported':
      return workload.auditSupported;
    default:
      return false;
  }
}

List<Widget> _panelInfoLines(
  OperatorWorkloadDescriptor workload,
  OperatorPanelDescriptor panel,
) {
  switch (panel.panelType) {
    case 'summary':
      return _summaryLines(workload, panel);
    case 'capability':
      return _capabilityLines(workload, panel);
    case 'evidence':
      return _evidenceLines(workload.ownershipReference, panel);
    case 'lifecycle':
    case 'dry_run':
    case 'audit_log':
    case 'post_verification':
    case 'recovery':
    case 'external_reference':
      return _descriptorLines(panel);
    default:
      return _descriptorLines(panel);
  }
}

List<Widget> _summaryLines(
  OperatorWorkloadDescriptor workload,
  OperatorPanelDescriptor panel,
) {
  final fields = _renderSchemaFields(panel, const [
    'workload_id',
    'operator_id',
    'label',
    'domain',
    'risk_class',
    'status',
    'authority_owner',
    'backing_route',
  ]);
  return [
    for (final field in fields)
      _InfoLine(label: field, value: _workloadFieldValue(workload, field)),
  ];
}

List<Widget> _capabilityLines(
  OperatorWorkloadDescriptor workload,
  OperatorPanelDescriptor panel,
) {
  final fields = _renderSchemaFields(panel, const [
    'supported_modes',
    'dry_run_supported',
    'execute_supported',
    'evidence_supported',
    'audit_supported',
  ]);
  return [
    for (final field in fields)
      _InfoLine(label: field, value: _workloadFieldValue(workload, field)),
  ];
}

List<Widget> _evidenceLines(
  CanonicalProjectionReference reference,
  OperatorPanelDescriptor panel,
) {
  final fields = _renderSchemaFields(panel, const [
    'projection_key',
    'owner',
    'reference_kind',
    'module_path',
    'symbol',
    'route_path',
    'lookup',
    'authority_note',
    'unresolved_reason',
    'suggested_next_tool',
  ]);
  return [
    for (final field in fields)
      _InfoLine(label: field, value: _referenceFieldValue(reference, field)),
  ];
}

List<Widget> _descriptorLines(OperatorPanelDescriptor panel) {
  return [
    _InfoLine(label: 'display_order', value: '${panel.displayOrder}'),
    _InfoLine(
      label: 'required_modes',
      value: _displayList(panel.requiredModes),
    ),
    _InfoLine(
      label: 'required_capabilities',
      value: _displayList(panel.requiredCapabilities),
    ),
    _InfoLine(label: 'visibility_policy', value: panel.visibilityPolicy),
    _InfoLine(label: 'data_source.kind', value: panel.dataSource.kind),
    _InfoLine(label: 'data_source.method', value: panel.dataSource.method),
    _InfoLine(
      label: 'data_source.route_template',
      value: panel.dataSource.routeTemplate,
    ),
    _InfoLine(
      label: 'data_source.required_params',
      value: _displayList(panel.dataSource.requiredParams),
    ),
    _InfoLine(
      label: 'data_source.response_contract',
      value: panel.dataSource.responseContract,
    ),
    _InfoLine(label: 'evidence_route', value: panel.evidenceRoute),
    _InfoLine(label: 'render_schema', value: _displayMap(panel.renderSchema)),
  ];
}

class _RenderSchemaSection {
  const _RenderSchemaSection({required this.label, required this.fields});

  final String label;
  final List<String> fields;
}

List<Widget> _routeEvidenceLines(
  OperatorPanelDescriptor panel,
  String resolvedRoute,
  Map<String, dynamic> payload,
) {
  final sections = _renderSchemaSections(panel, payload);
  return [
    _InfoLine(label: 'resolved_route', value: resolvedRoute),
    _InfoLine(
      label: 'response_contract',
      value: panel.dataSource.responseContract,
    ),
    for (final section in sections) ...[
      _PanelSectionHeading(section.label),
      for (final field in section.fields)
        _InfoLine(
          label: field,
          value: _payloadFieldDisplayValue(payload, field),
        ),
    ],
  ];
}

List<_RenderSchemaSection> _renderSchemaSections(
  OperatorPanelDescriptor panel,
  Map<String, dynamic> payload,
) {
  final rawSections = panel.renderSchema['sections'];
  if (rawSections is List) {
    final sections = rawSections
        .whereType<Map>()
        .map((section) {
          final fields = _stringList(section['fields']);
          final label = section['label'];
          return _RenderSchemaSection(
            label: label is String && label.trim().isNotEmpty
                ? label.trim()
                : 'Payload',
            fields: fields,
          );
        })
        .where((section) => section.fields.isNotEmpty)
        .toList(growable: false);
    if (sections.isNotEmpty) return sections;
  }

  final fallbackFields = payload.keys.map((key) => key.toString()).toList();
  return [
    _RenderSchemaSection(
      label: 'Payload',
      fields: _renderSchemaFields(panel, fallbackFields),
    ),
  ];
}

List<String> _renderSchemaFields(
  OperatorPanelDescriptor panel,
  List<String> fallback,
) {
  final fields = panel.renderSchema['fields'];
  if (fields is List) {
    final parsed = fields
        .whereType<String>()
        .map((field) => field.trim())
        .where((field) => field.isNotEmpty)
        .toList(growable: false);
    if (parsed.isNotEmpty) return parsed;
  }
  return fallback;
}

List<String> _stringList(Object? value) {
  if (value is! List) return const <String>[];
  return value
      .whereType<String>()
      .map((item) => item.trim())
      .where((item) => item.isNotEmpty)
      .toList(growable: false);
}

String? _payloadFieldDisplayValue(
  Map<String, dynamic> payload,
  String fieldPath,
) {
  if (_unsafeEvidenceField(fieldPath)) return 'redacted';
  final value = _payloadFieldValue(payload, fieldPath);
  if (value == null) return null;
  return _displaySafeEvidenceObject(value);
}

Object? _payloadFieldValue(Map<String, dynamic> payload, String fieldPath) {
  final segments = fieldPath
      .split('.')
      .map((segment) => segment.trim())
      .where((segment) => segment.isNotEmpty)
      .toList(growable: false);
  if (segments.isEmpty) return null;
  return _payloadPathValue(payload, segments);
}

Object? _payloadPathValue(Object? current, List<String> segments) {
  if (segments.isEmpty) return current;
  if (current is Map) {
    final segment = segments.first;
    if (!current.containsKey(segment)) return null;
    return _payloadPathValue(current[segment], segments.sublist(1));
  }
  if (current is Iterable) {
    final values = current
        .map((item) => _payloadPathValue(item, segments))
        .where((value) => value != null)
        .toList(growable: false);
    if (values.isEmpty) return null;
    return _flattenEvidenceValues(values);
  }
  return null;
}

List<Object?> _flattenEvidenceValues(Iterable<Object?> values) {
  final flattened = <Object?>[];
  for (final value in values) {
    if (value is Iterable) {
      flattened.addAll(_flattenEvidenceValues(value));
      continue;
    }
    flattened.add(value);
  }
  return flattened;
}

String _displaySafeEvidenceObject(Object? value, [String? key]) {
  if (key != null && _unsafeEvidenceField(key)) return 'redacted';
  if (value == null) return 'null';
  if (value is Map) {
    return value.entries
        .map(
          (entry) =>
              '${entry.key}: ${_displaySafeEvidenceObject(entry.value, '${entry.key}')}',
        )
        .join(', ');
  }
  if (value is Iterable) {
    return value.map(_displaySafeEvidenceObject).join(', ');
  }
  return _displayObject(value);
}

bool _unsafeEvidenceField(String field) {
  final normalized = field.toLowerCase();
  if (normalized == 'active_refresh_tokens') return false;
  return normalized.contains('provider_token') ||
      normalized.contains('raw_jws') ||
      normalized.contains('signed_url') ||
      normalized.contains('receipt_token') ||
      normalized.contains('access_token') ||
      normalized.contains('refresh_token') ||
      normalized.contains('storage_path');
}

String? _workloadFieldValue(OperatorWorkloadDescriptor workload, String field) {
  switch (field) {
    case 'workload_id':
      return workload.workloadId;
    case 'operator_id':
      return workload.operatorId;
    case 'label':
      return workload.label;
    case 'domain':
      return workload.domain;
    case 'risk_class':
      return workload.riskClass;
    case 'status':
      return workload.status;
    case 'supported_modes':
      return _displayList(workload.supportedModes);
    case 'authority_owner':
      return workload.authorityOwner;
    case 'backing_route':
      return workload.backingRoute;
    case 'dry_run_supported':
      return _bool(workload.dryRunSupported);
    case 'execute_supported':
      return _bool(workload.executeSupported);
    case 'evidence_supported':
      return _bool(workload.evidenceSupported);
    case 'audit_supported':
      return _bool(workload.auditSupported);
    default:
      return 'not mounted';
  }
}

String? _referenceFieldValue(
  CanonicalProjectionReference reference,
  String field,
) {
  switch (field) {
    case 'projection_key':
      return reference.projectionKey;
    case 'owner':
      return reference.owner;
    case 'reference_kind':
      return reference.referenceKind;
    case 'module_path':
      return reference.modulePath;
    case 'symbol':
      return reference.symbol;
    case 'route_path':
      return reference.routePath;
    case 'lookup':
      return _displayLookup(reference.lookup);
    case 'authority_note':
      return reference.authorityNote;
    case 'unresolved_reason':
      return reference.unresolvedReason;
    case 'suggested_next_tool':
      return reference.suggestedNextTool;
    default:
      return 'not mounted';
  }
}

String _panelKey(OperatorPanelDescriptor panel) {
  switch (panel.panelType) {
    case 'summary':
      return 'operator-detail-panel';
    case 'capability':
      return 'operator-capability-panel';
    case 'evidence':
      return 'operator-evidence-panel';
    default:
      return 'operator-panel-${panel.panelId ?? panel.panelType ?? 'unknown'}';
  }
}

IconData _panelIcon(String? panelType) {
  switch (panelType) {
    case 'summary':
      return Icons.badge_outlined;
    case 'capability':
      return Icons.tune_outlined;
    case 'evidence':
      return Icons.fact_check_outlined;
    case 'lifecycle':
      return Icons.account_tree_outlined;
    case 'dry_run':
      return Icons.rule_outlined;
    case 'audit_log':
      return Icons.receipt_long_outlined;
    case 'post_verification':
      return Icons.verified_outlined;
    case 'recovery':
      return Icons.healing_outlined;
    case 'external_reference':
      return Icons.open_in_new_outlined;
    default:
      return Icons.widgets_outlined;
  }
}

Color _panelAccent(String? panelType) {
  switch (panelType) {
    case 'summary':
      return const Color(0xFFFFC46B);
    case 'capability':
      return const Color(0xFFBBA7FF);
    case 'evidence':
      return const Color(0xFF9FB2D8);
    case 'lifecycle':
      return const Color(0xFF87E7E7);
    case 'dry_run':
      return const Color(0xFF8DE39D);
    case 'audit_log':
      return const Color(0xFFF79AB8);
    case 'post_verification':
      return const Color(0xFF9BE6A6);
    case 'recovery':
      return const Color(0xFFFFA28B);
    case 'external_reference':
      return const Color(0xFF82C8FF);
    default:
      return const Color(0xFFC2A0FF);
  }
}

String _displayLookup(Map<String, String?> lookup) {
  if (lookup.isEmpty) return 'none';
  return lookup.entries
      .map((entry) => '${entry.key}=${entry.value ?? 'null'}')
      .join(', ');
}

String _displayList(List<String> values) {
  if (values.isEmpty) return 'none';
  return values.join(', ');
}

String _displayMap(Map<String, dynamic> value) {
  if (value.isEmpty) return 'none';
  return value.entries
      .map((entry) => '${entry.key}: ${_displayObject(entry.value)}')
      .join(', ');
}

String _displayObject(Object? value) {
  if (value == null) return 'null';
  if (value is String) return value;
  if (value is bool || value is num) return value.toString();
  if (value is Iterable) return value.map(_displayObject).join(', ');
  if (value is Map) {
    return value.entries
        .map((entry) => '${entry.key}: ${_displayObject(entry.value)}')
        .join(', ');
  }
  return value.toString();
}
