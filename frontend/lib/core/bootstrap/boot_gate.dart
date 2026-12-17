import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';

import 'boot_bridge.dart';
import 'boot_config.dart';
import 'boot_log.dart';
import 'effects_policy.dart';

class BootGate extends StatefulWidget {
  const BootGate({super.key, required this.config, required this.child});

  final BootConfig config;
  final Widget child;

  @override
  State<BootGate> createState() => _BootGateState();
}

class _BootGateState extends State<BootGate> {
  bool _started = false;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_started) return;
    _started = true;
    unawaited(_run());
  }

  Future<void> _run() async {
    BootLog.transition(
      from: 'dart_run_app',
      to: 'dart_warmup_start',
      phase: BootPhase.firstRender,
      owner: 'boot_gate',
    );
    EffectsPolicyController.set(widget.config.effectsPolicy);

    BootLog.transition(
      from: 'dart_warmup_start',
      to: 'dart_allow_first_frame',
      phase: BootPhase.firstRender,
      owner: 'boot_gate',
    );

    WidgetsBinding.instance.addPostFrameCallback((_) {
      BootLog.event(
        'boot.first_render',
        const <String, Object?>{},
        phase: BootPhase.firstRender,
        owner: 'boot_gate',
        outcome: 'complete',
      );
    });

    if (kIsWeb) {
      try {
        WidgetsBinding.instance.allowFirstFrame();
      } catch (_) {
      }
      WidgetsBinding.instance.addPostFrameCallback((_) {
        BootLog.transition(
          from: 'dart_allow_first_frame',
          to: 'dart_app_ready',
          phase: BootPhase.firstRender,
          owner: 'boot_gate',
        );
        BootBridge.appReady({
          'boot_id': widget.config.bootId,
          'startup_trace_id': BootLog.startupTraceId,
          'renderer_mode': widget.config.rendererMode,
          'effects_policy': widget.config.effectsPolicy.name,
        });
      });
    }
  }

  @override
  Widget build(BuildContext context) => widget.child;
}
