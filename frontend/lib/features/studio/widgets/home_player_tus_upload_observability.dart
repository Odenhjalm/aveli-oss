import 'dart:async';

import 'package:aveli/domain/services/analytics_service.dart';

const homePlayerTusUploadStarted = 'home_player_tus_upload_started';
const homePlayerTusUploadCompleted = 'home_player_tus_upload_completed';
const homePlayerTusUploadFailed = 'home_player_tus_upload_failed';
const homePlayerTusUploadCancelled = 'home_player_tus_upload_cancelled';
const homePlayerTusTransportExpired = 'home_player_tus_transport_expired';

const homePlayerUploadPlaneTransport = 'transport';

typedef HomePlayerTusUploadTelemetrySink =
    void Function(HomePlayerTusUploadTelemetry event);

void logHomePlayerTusUploadTelemetry(HomePlayerTusUploadTelemetry event) {
  unawaited(
    AnalyticsService.instance.logEvent(
      event.eventName,
      parameters: event.toSafeFields(),
    ),
  );
}

class HomePlayerTusUploadTelemetry {
  const HomePlayerTusUploadTelemetry({
    required this.eventName,
    required this.plane,
    required this.result,
    required this.mediaAssetId,
    required this.uploadSessionId,
    required this.uploadProtocol,
    required this.totalBytes,
    this.sentBytes,
    this.failureKind,
    this.failureStage,
    this.statusCode,
    this.method,
    this.transportHost,
    this.metadataKeyCount = 0,
  });

  final String eventName;
  final String plane;
  final String result;
  final String mediaAssetId;
  final String uploadSessionId;
  final String uploadProtocol;
  final int totalBytes;
  final int? sentBytes;
  final String? failureKind;
  final String? failureStage;
  final int? statusCode;
  final String? method;
  final String? transportHost;
  final int metadataKeyCount;

  Map<String, Object?> toSafeFields() {
    return <String, Object?>{
      'event': eventName,
      'plane': plane,
      'result': result,
      'media_asset_id': mediaAssetId,
      'upload_session_id': uploadSessionId,
      'upload_protocol': uploadProtocol,
      'total_bytes': totalBytes,
      if (sentBytes != null) 'sent_bytes': sentBytes,
      if (failureKind != null) 'failure_kind': failureKind,
      if (failureStage != null) 'failure_stage': failureStage,
      if (statusCode != null) 'status_code': statusCode,
      if (method != null) 'method': method,
      if (transportHost != null) 'transport_host': transportHost,
      if (metadataKeyCount > 0) 'metadata_key_count': metadataKeyCount,
    };
  }
}
