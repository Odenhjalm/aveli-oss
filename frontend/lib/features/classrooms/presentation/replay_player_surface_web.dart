// ignore_for_file: uri_does_not_exist, avoid_web_libraries_in_flutter, deprecated_member_use

import 'dart:async';
import 'dart:html' as html;
import 'dart:js_util' as js_util;
import 'dart:ui_web' as ui_web;

import 'package:flutter/material.dart';
import 'package:aveli/shared/media/runtime/media_arbitration_claim_handle.dart';
import 'package:aveli/shared/media/runtime/media_arbitration_controller.dart';

const bool supportsReplayPlayback = true;

const String _vendoredHlsUrl = '/vendor/hls_1.4.10.js';
const String _hlsMimeType = 'application/vnd.apple.mpegurl';

class ReplayPlayerSurface extends StatefulWidget {
  const ReplayPlayerSurface({
    super.key,
    required this.playbackUri,
    required this.title,
    this.onEngineEvent,
  });

  final Uri playbackUri;
  final String title;
  final ValueChanged<String>? onEngineEvent;

  @override
  State<ReplayPlayerSurface> createState() => _ReplayPlayerSurfaceState();
}

class _ReplayPlayerSurfaceState extends State<ReplayPlayerSurface> {
  static Future<void>? _hlsJsLoading;
  late final String _viewType =
      'aveli-replay-player-${DateTime.now().microsecondsSinceEpoch}';
  late final html.VideoElement _video;
  late final MediaArbitrationClaimHandle _claim;
  Object? _hls;
  String? _failureMessage;
  bool _needsManualPlay = false;
  int _attachmentRevision = 0;
  final List<StreamSubscription<html.Event>> _subscriptions = [];

  @override
  void initState() {
    super.initState();
    _claim = MediaArbitrationClaimHandle(
      id: _viewType,
      domain: MediaPlaybackDomain.inlineMedia,
      owner: 'ReplayPlayerSurface',
    );
    _video = html.VideoElement()
      ..controls = true
      ..autoplay = true
      ..setAttribute('playsinline', 'true')
      ..style.width = '100%'
      ..style.height = '100%'
      ..style.backgroundColor = '#000';
    for (final name in const [
      'loadedmetadata',
      'play',
      'playing',
      'pause',
      'error',
      'ended',
    ]) {
      _subscriptions.add(
        _video.on[name].listen((_) {
          if (name == 'play' || name == 'playing') {
            _claim.acquire();
          } else if (name == 'pause' || name == 'error' || name == 'ended') {
            _claim.release();
          }
          if (name == 'error') _detach();
          if (name != 'play' && name != 'pause') _report(name);
        }),
      );
    }
    ui_web.platformViewRegistry.registerViewFactory(_viewType, (_) => _video);
    _scheduleAttach();
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _claim.bind(context);
  }

  @override
  void didUpdateWidget(covariant ReplayPlayerSurface oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.playbackUri == widget.playbackUri) return;
    _detach();
    _failureMessage = null;
    _needsManualPlay = false;
    _scheduleAttach();
  }

  void _report(String event) {
    if (!mounted) return;
    if (const {
      'error',
      'hlsjs_load_failed',
      'hlsjs_unsupported',
      'hlsjs_fatal_error',
      'hlsjs_attach_failed',
    }.contains(event)) {
      setState(() {
        _failureMessage =
            'Återblicken kunde inte spelas upp. Gå tillbaka och öppna den igen.';
      });
    } else if (event == 'play_rejected' || event == 'playing') {
      setState(() => _needsManualPlay = event == 'play_rejected');
    }
    widget.onEngineEvent?.call(event);
  }

  void _scheduleAttach() {
    final revision = ++_attachmentRevision;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_isCurrent(revision)) unawaited(_attach(revision));
    });
  }

  bool _isCurrent(int revision) => mounted && revision == _attachmentRevision;

  Future<void> _attach(int revision) async {
    final source = widget.playbackUri.toString();
    _claim.acquire();
    if (_video.canPlayType(_hlsMimeType).isNotEmpty) {
      _report('engine_native');
      _video.src = source;
      unawaited(_play(revision));
      return;
    }
    try {
      await _ensureHlsJs();
    } catch (_) {
      if (!_isCurrent(revision)) return;
      _claim.release();
      _report('hlsjs_load_failed');
      return;
    }
    if (!_isCurrent(revision)) return;
    try {
      final hlsClass = js_util.getProperty<Object?>(html.window, 'Hls');
      final supported =
          hlsClass != null &&
          js_util.callMethod<bool>(hlsClass, 'isSupported', const []);
      if (!supported) {
        _claim.release();
        _report('hlsjs_unsupported');
        return;
      }
      _report('engine_hlsjs');
      final hls = js_util.callConstructor<Object>(hlsClass, const []);
      _hls = hls;
      final events = js_util.getProperty<Object>(hlsClass, 'Events');
      final errorEvent = js_util.getProperty<String>(events, 'ERROR');
      js_util.callMethod<void>(hls, 'on', [
        errorEvent,
        js_util.allowInterop((Object? _, Object? data) {
          if (!_isCurrent(revision) || !identical(_hls, hls)) return;
          if (data == null ||
              js_util.getProperty<Object?>(data, 'fatal') != true) {
            return;
          }
          _detach();
          _report('hlsjs_fatal_error');
        }),
      ]);
      js_util.callMethod<void>(hls, 'loadSource', [source]);
      if (!_isCurrent(revision)) return;
      js_util.callMethod<void>(hls, 'attachMedia', [_video]);
      if (!_isCurrent(revision)) return;
      unawaited(_play(revision));
    } catch (_) {
      if (!_isCurrent(revision)) return;
      _detach();
      _report('hlsjs_attach_failed');
    }
  }

  Future<void> _play(int revision) async {
    try {
      await _video.play();
    } catch (_) {
      if (!_isCurrent(revision)) return;
      _claim.release();
      _report('play_rejected');
    }
  }

  Future<void> _ensureHlsJs() {
    if (js_util.getProperty<Object?>(html.window, 'Hls') != null) {
      return Future<void>.value();
    }
    return _hlsJsLoading ??= _loadHlsJs().whenComplete(() {
      _hlsJsLoading = null;
    });
  }

  Future<void> _loadHlsJs() async {
    final completer = Completer<void>();
    final script = html.ScriptElement()
      ..src = _vendoredHlsUrl
      ..async = true;
    final loaded = script.onLoad.listen((_) {
      if (!completer.isCompleted) completer.complete();
    });
    final failed = script.onError.listen((_) {
      if (!completer.isCompleted) {
        completer.completeError(StateError('vendored hls.js did not load'));
      }
    });
    try {
      final head = html.document.head;
      if (head == null) throw StateError('document head unavailable');
      head.append(script);
      await completer.future.timeout(const Duration(seconds: 15));
    } catch (_) {
      script.remove();
      rethrow;
    } finally {
      await loaded.cancel();
      await failed.cancel();
    }
  }

  void _detach() {
    _attachmentRevision++;
    _claim.release();
    final hls = _hls;
    _hls = null;
    if (hls != null) {
      try {
        js_util.callMethod<void>(hls, 'destroy', const []);
      } catch (_) {}
    }
    _video.pause();
    _video.removeAttribute('src');
    _video.load();
  }

  @override
  void dispose() {
    for (final subscription in _subscriptions) {
      subscription.cancel();
    }
    _detach();
    _claim.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (_failureMessage != null) {
      return Semantics(
        liveRegion: true,
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Text(_failureMessage!, textAlign: TextAlign.center),
        ),
      );
    }
    if (!_needsManualPlay) return _buildVideo();
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        Flexible(child: _buildVideo()),
        const Padding(
          padding: EdgeInsets.all(12),
          child: Text('Tryck på spela i videon för att starta återblicken.'),
        ),
      ],
    );
  }

  Widget _buildVideo() {
    return ClipRRect(
      borderRadius: BorderRadius.circular(12),
      child: AspectRatio(
        aspectRatio: 16 / 9,
        child: HtmlElementView(viewType: _viewType),
      ),
    );
  }
}
