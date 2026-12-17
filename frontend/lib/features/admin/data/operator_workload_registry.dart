import 'package:aveli/features/admin/data/canonical_admin_view.dart';

class OperatorWorkloadRegistry {
  const OperatorWorkloadRegistry({
    required this.schemaVersion,
    required this.authorityNote,
    required this.observatoryRuntimeNote,
    required this.mutationAuthorityNote,
    required this.workloads,
    required this.panelRegistry,
  });

  final String? schemaVersion;
  final String? authorityNote;
  final String? observatoryRuntimeNote;
  final String? mutationAuthorityNote;
  final List<OperatorWorkloadDescriptor> workloads;
  final OperatorPanelRegistry panelRegistry;

  factory OperatorWorkloadRegistry.fromJson(Object? payload) {
    final json = _map(payload);
    return OperatorWorkloadRegistry(
      schemaVersion: _string(json['schema_version']),
      authorityNote: _string(json['authority_note']),
      observatoryRuntimeNote: _string(json['observatory_runtime_note']),
      mutationAuthorityNote: _string(json['mutation_authority_note']),
      workloads: _list(
        json['workloads'],
      ).map(OperatorWorkloadDescriptor.fromJson).toList(growable: false),
      panelRegistry: OperatorPanelRegistry.fromJson(json['panel_registry']),
    );
  }

  OperatorWorkloadDescriptor? workloadById(String workloadId) {
    final normalized = workloadId.trim();
    for (final workload in workloads) {
      if (workload.workloadId == normalized) {
        return workload;
      }
    }
    return null;
  }
}

class OperatorPanelRegistry {
  const OperatorPanelRegistry({
    required this.schemaVersion,
    required this.authorityNote,
    required this.panels,
  });

  final String? schemaVersion;
  final String? authorityNote;
  final List<OperatorPanelDescriptor> panels;

  factory OperatorPanelRegistry.fromJson(Object? payload) {
    final json = _map(payload);
    return OperatorPanelRegistry(
      schemaVersion: _string(json['schema_version']),
      authorityNote: _string(json['authority_note']),
      panels: _list(
        json['panels'],
      ).map(OperatorPanelDescriptor.fromJson).toList(growable: false),
    );
  }

  List<OperatorPanelDescriptor> panelsFor(String? workloadId) {
    final normalized = workloadId?.trim();
    if (normalized == null || normalized.isEmpty) {
      return const <OperatorPanelDescriptor>[];
    }
    final matching = panels
        .where((panel) => panel.supportedWorkloadIds.contains(normalized))
        .toList(growable: false);
    return [...matching]
      ..sort((a, b) => a.displayOrder.compareTo(b.displayOrder));
  }
}

class OperatorPanelDescriptor {
  const OperatorPanelDescriptor({
    required this.panelId,
    required this.supportedWorkloadIds,
    required this.panelType,
    required this.label,
    required this.displayOrder,
    required this.requiredModes,
    required this.requiredCapabilities,
    required this.visibilityPolicy,
    required this.dataSource,
    required this.evidenceRoute,
    required this.renderSchema,
    required this.authorityNote,
    required this.redactionPolicy,
    required this.emptyState,
    required this.disabledReason,
  });

  final String? panelId;
  final List<String> supportedWorkloadIds;
  final String? panelType;
  final String? label;
  final int displayOrder;
  final List<String> requiredModes;
  final List<String> requiredCapabilities;
  final String? visibilityPolicy;
  final OperatorPanelDataSource dataSource;
  final String? evidenceRoute;
  final Map<String, dynamic> renderSchema;
  final String? authorityNote;
  final String? redactionPolicy;
  final String? emptyState;
  final String? disabledReason;

  factory OperatorPanelDescriptor.fromJson(Object? payload) {
    final json = _map(payload);
    return OperatorPanelDescriptor(
      panelId: _string(json['panel_id']),
      supportedWorkloadIds: _stringList(json['supported_workload_ids']),
      panelType: _string(json['panel_type']),
      label: _string(json['label']),
      displayOrder: _int(json['display_order']) ?? 0,
      requiredModes: _stringList(json['required_modes']),
      requiredCapabilities: _stringList(json['required_capabilities']),
      visibilityPolicy: _string(json['visibility_policy']),
      dataSource: OperatorPanelDataSource.fromJson(json['data_source']),
      evidenceRoute: _string(json['evidence_route']),
      renderSchema: _map(json['render_schema']),
      authorityNote: _string(json['authority_note']),
      redactionPolicy: _string(json['redaction_policy']),
      emptyState: _string(json['empty_state']),
      disabledReason: _string(json['disabled_reason']),
    );
  }
}

class OperatorPanelDataSource {
  const OperatorPanelDataSource({
    required this.kind,
    required this.method,
    required this.routeTemplate,
    required this.requiredParams,
    required this.responseContract,
  });

  final String? kind;
  final String? method;
  final String? routeTemplate;
  final List<String> requiredParams;
  final String? responseContract;

  factory OperatorPanelDataSource.fromJson(Object? payload) {
    final json = _map(payload);
    return OperatorPanelDataSource(
      kind: _string(json['kind']),
      method: _string(json['method']),
      routeTemplate: _string(json['route_template']),
      requiredParams: _stringList(json['required_params']),
      responseContract: _string(json['response_contract']),
    );
  }
}

class OperatorWorkloadDescriptor {
  const OperatorWorkloadDescriptor({
    required this.workloadId,
    required this.operatorId,
    required this.label,
    required this.domain,
    required this.riskClass,
    required this.status,
    required this.supportedModes,
    required this.authorityOwner,
    required this.backingRoute,
    required this.dryRunSupported,
    required this.executeSupported,
    required this.evidenceSupported,
    required this.auditSupported,
    required this.ownershipReference,
  });

  final String? workloadId;
  final String? operatorId;
  final String? label;
  final String? domain;
  final String? riskClass;
  final String? status;
  final List<String> supportedModes;
  final String? authorityOwner;
  final String? backingRoute;
  final bool dryRunSupported;
  final bool executeSupported;
  final bool evidenceSupported;
  final bool auditSupported;
  final CanonicalProjectionReference ownershipReference;

  factory OperatorWorkloadDescriptor.fromJson(Object? payload) {
    final json = _map(payload);
    return OperatorWorkloadDescriptor(
      workloadId: _string(json['workload_id']),
      operatorId: _string(json['operator_id']),
      label: _string(json['label']),
      domain: _string(json['domain']),
      riskClass: _string(json['risk_class']),
      status: _string(json['status']),
      supportedModes: _stringList(json['supported_modes']),
      authorityOwner: _string(json['authority_owner']),
      backingRoute: _string(json['backing_route']),
      dryRunSupported: _bool(json['dry_run_supported']),
      executeSupported: _bool(json['execute_supported']),
      evidenceSupported: _bool(json['evidence_supported']),
      auditSupported: _bool(json['audit_supported']),
      ownershipReference: CanonicalProjectionReference.fromJson(
        json['ownership_reference'],
      ),
    );
  }
}

Map<String, dynamic> _map(Object? value) {
  if (value is Map<String, dynamic>) return value;
  if (value is Map) return Map<String, dynamic>.from(value);
  return const <String, dynamic>{};
}

List<Object?> _list(Object? value) {
  if (value is List) return value;
  return const <Object?>[];
}

String? _string(Object? value) {
  if (value is! String) return null;
  final normalized = value.trim();
  return normalized.isEmpty ? null : normalized;
}

List<String> _stringList(Object? value) {
  if (value is! List) return const <String>[];
  return value
      .whereType<String>()
      .map((item) => item.trim())
      .where((item) => item.isNotEmpty)
      .toList(growable: false);
}

bool _bool(Object? value) => value == true;

int? _int(Object? value) {
  if (value is int) return value;
  if (value is num) return value.toInt();
  if (value is String) return int.tryParse(value.trim());
  return null;
}
