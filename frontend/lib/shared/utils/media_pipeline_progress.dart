String? mediaPipelineProgressLabel({
  required String assetState,
  String? pipelineStage,
}) {
  final normalizedAssetState = assetState.trim().toLowerCase();
  final normalizedStage = pipelineStage?.trim().toLowerCase();

  if (normalizedAssetState == 'ready') {
    return null;
  }
  if (normalizedAssetState == 'failed') {
    return 'Misslyckades';
  }
  if (normalizedAssetState == 'uploaded' &&
      (normalizedStage == null ||
          normalizedStage.isEmpty ||
          normalizedStage == 'uploaded')) {
    return 'Väntar på bearbetning';
  }

  return switch (normalizedStage) {
    'uploaded' => 'Väntar på bearbetning',
    'processing' ||
    'processing_started' ||
    'attempting' ||
    'attempt_started' => 'Startar bearbetning',
    'source_materialized' => 'Förbereder ljud',
    'transcoding' || 'transcode_started' => 'Konverterar till MP3',
    'transcoded' ||
    'transcode_completed' ||
    'derived_uploaded' ||
    'derived_upload_completed' => 'Slutför',
    'deferred' => 'Väntar på källa',
    'retry_scheduled' => 'Försöker igen snart',
    'failed' => 'Misslyckades',
    'ready' => null,
    'observability_gap' => 'Väntar på status',
    null || '' =>
      normalizedAssetState == 'processing'
          ? 'Väntar på status'
          : 'Status okänd',
    _ => 'Status okänd',
  };
}
