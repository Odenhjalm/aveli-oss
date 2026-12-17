import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';

class AveliPhoneOrientationPolicy {
  AveliPhoneOrientationPolicy._();

  static const List<DeviceOrientation> _portraitOnly = [
    DeviceOrientation.portraitUp,
  ];

  static const List<DeviceOrientation> _videoPlayback = [
    DeviceOrientation.portraitUp,
    DeviceOrientation.landscapeLeft,
    DeviceOrientation.landscapeRight,
  ];

  static bool _phonePolicyActive = false;
  static int _videoSurfaceCount = 0;
  static String? _lastAppliedSignature;

  static bool get _supportsScopedOrientation {
    return !kIsWeb && defaultTargetPlatform == TargetPlatform.iOS;
  }

  static void configureForViewport(Size size) {
    final isPhoneWidth = size.shortestSide < 600;
    if (_phonePolicyActive == isPhoneWidth) {
      return;
    }
    _phonePolicyActive = isPhoneWidth;
    _applyCurrentPolicy();
  }

  static void clearViewportPolicy() {
    if (!_phonePolicyActive) {
      return;
    }
    _phonePolicyActive = false;
    _applyCurrentPolicy();
  }

  static void enterVideoPlaybackSurface() {
    _videoSurfaceCount += 1;
    _applyCurrentPolicy();
  }

  static void leaveVideoPlaybackSurface() {
    if (_videoSurfaceCount > 0) {
      _videoSurfaceCount -= 1;
    }
    _applyCurrentPolicy();
  }

  static void _applyCurrentPolicy() {
    if (!_supportsScopedOrientation) {
      return;
    }
    final orientations = _phonePolicyActive
        ? (_videoSurfaceCount > 0 ? _videoPlayback : _portraitOnly)
        : const <DeviceOrientation>[];
    final signature = orientations
        .map((orientation) => orientation.name)
        .join('|');
    if (_lastAppliedSignature == signature) {
      return;
    }
    _lastAppliedSignature = signature;
    unawaited(SystemChrome.setPreferredOrientations(orientations));
  }

  @visibleForTesting
  static void resetForTesting() {
    _phonePolicyActive = false;
    _videoSurfaceCount = 0;
    _lastAppliedSignature = null;
  }
}

class AveliPhoneOrientationGate extends StatefulWidget {
  const AveliPhoneOrientationGate({super.key, required this.child});

  final Widget child;

  @override
  State<AveliPhoneOrientationGate> createState() =>
      _AveliPhoneOrientationGateState();
}

class _AveliPhoneOrientationGateState extends State<AveliPhoneOrientationGate> {
  Size? _lastViewport;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _syncPolicy();
  }

  @override
  void didUpdateWidget(covariant AveliPhoneOrientationGate oldWidget) {
    super.didUpdateWidget(oldWidget);
    _syncPolicy();
  }

  @override
  void dispose() {
    AveliPhoneOrientationPolicy.clearViewportPolicy();
    super.dispose();
  }

  void _syncPolicy() {
    final viewport = MediaQuery.sizeOf(context);
    if (_lastViewport == viewport) {
      return;
    }
    _lastViewport = viewport;
    AveliPhoneOrientationPolicy.configureForViewport(viewport);
  }

  @override
  Widget build(BuildContext context) => widget.child;
}

class VideoOrientationScope extends StatefulWidget {
  const VideoOrientationScope({super.key, required this.child});

  final Widget child;

  @override
  State<VideoOrientationScope> createState() => _VideoOrientationScopeState();
}

class _VideoOrientationScopeState extends State<VideoOrientationScope> {
  @override
  void initState() {
    super.initState();
    AveliPhoneOrientationPolicy.enterVideoPlaybackSurface();
  }

  @override
  void dispose() {
    AveliPhoneOrientationPolicy.leaveVideoPlaybackSurface();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => widget.child;
}
