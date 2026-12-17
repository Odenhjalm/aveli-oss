import 'package:equatable/equatable.dart';

final class VideoProcessingRuntimeSupport extends Equatable {
  const VideoProcessingRuntimeSupport({
    required this.available,
    required this.reasonCode,
  });

  const VideoProcessingRuntimeSupport.available()
    : available = true,
      reasonCode = 'video_processing_capability.web_bridge_supported';

  const VideoProcessingRuntimeSupport.unavailable(this.reasonCode)
    : available = false;

  final bool available;
  final String reasonCode;

  @override
  List<Object?> get props => [available, reasonCode];
}
