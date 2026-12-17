import 'package:aveli/shared/media/capture/local_media_session.dart';
import 'package:aveli/shared/utils/media_permissions.dart';

final class AveliLocalMediaPermissionGate implements LocalMediaPermissionGate {
  const AveliLocalMediaPermissionGate();

  @override
  Future<LocalMediaPermissionDecision> request({
    required bool camera,
    required bool microphone,
  }) async {
    final result = await requestMediaPermissions(
      camera: camera,
      microphone: microphone,
    );
    return LocalMediaPermissionDecision(
      cameraGranted: !camera || result.granted,
      microphoneGranted: !microphone || result.granted,
      cameraPermanentlyDenied: camera && result.permanentlyDenied,
      microphonePermanentlyDenied: microphone && result.permanentlyDenied,
    );
  }
}
