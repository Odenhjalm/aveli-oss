import 'package:flutter/rendering.dart';
import 'package:flutter/widgets.dart';

class ColdStartPresentation extends ValueNotifier<bool> {
  ColdStartPresentation({this.onDestinationPainted}) : super(false);

  final VoidCallback? onDestinationPainted;
  final Set<Object> _holdingPages = {};
  Object? _destination;
  bool Function()? _canReveal;
  bool _scheduled = false;
  bool _disposed = false;

  void hold(Object page) {
    if (!value) _holdingPages.add(page);
  }

  void release(Object page) {
    if (_holdingPages.remove(page)) _checkAfterPaint();
  }

  void _attach(Object destination, bool Function() canReveal) {
    if (value) return;
    _destination = destination;
    _canReveal = canReveal;
    _checkAfterPaint();
  }

  void _detach(Object destination) {
    if (_destination == destination) {
      _destination = null;
      _canReveal = null;
    }
  }

  void _checkAfterPaint() {
    if (_scheduled || value || _disposed) return;
    _scheduled = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _scheduled = false;
      if (_disposed || _holdingPages.isNotEmpty || _canReveal?.call() != true) {
        return;
      }
      _destination = null;
      _canReveal = null;
      value = true;
      onDestinationPainted?.call();
    });
    WidgetsBinding.instance.ensureVisualUpdate();
  }

  @override
  void dispose() {
    _disposed = true;
    _holdingPages.clear();
    _destination = null;
    _canReveal = null;
    super.dispose();
  }
}

class ColdStartPresentationScope extends InheritedWidget {
  const ColdStartPresentationScope({
    super.key,
    required this.presentation,
    required super.child,
  });

  final ColdStartPresentation presentation;

  static ColdStartPresentation? maybeOf(BuildContext context) => context
      .dependOnInheritedWidgetOfExactType<ColdStartPresentationScope>()
      ?.presentation;

  @override
  bool updateShouldNotify(ColdStartPresentationScope oldWidget) =>
      oldWidget.presentation != presentation;
}

class ColdStartDestinationProbe extends StatefulWidget {
  const ColdStartDestinationProbe({
    super.key,
    this.changes,
    this.hasDestination,
    required this.child,
  });

  final Listenable? changes;
  final bool Function()? hasDestination;
  final Widget child;

  @override
  State<ColdStartDestinationProbe> createState() =>
      _ColdStartDestinationProbeState();
}

class _ColdStartDestinationProbeState extends State<ColdStartDestinationProbe> {
  ColdStartPresentation? _presentation;
  bool _painted = false;

  void _routeChanged() => _presentation?._checkAfterPaint();

  void _didPaint() {
    if (_painted) return;
    _painted = true;
    _routeChanged();
  }

  bool _canReveal() => _painted && (widget.hasDestination?.call() ?? true);

  @override
  void initState() {
    super.initState();
    widget.changes?.addListener(_routeChanged);
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final presentation = ColdStartPresentationScope.maybeOf(context);
    if (_presentation != presentation) {
      _presentation?._detach(this);
      _presentation = presentation;
      presentation?._attach(this, _canReveal);
    }
  }

  @override
  void didUpdateWidget(ColdStartDestinationProbe oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.changes != widget.changes) {
      oldWidget.changes?.removeListener(_routeChanged);
      widget.changes?.addListener(_routeChanged);
    }
    _routeChanged();
  }

  @override
  void dispose() {
    _presentation?._detach(this);
    widget.changes?.removeListener(_routeChanged);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) =>
      _PaintWitness(onPaint: _didPaint, child: widget.child);
}

class _PaintWitness extends SingleChildRenderObjectWidget {
  const _PaintWitness({required this.onPaint, required super.child});
  final VoidCallback onPaint;

  @override
  RenderObject createRenderObject(BuildContext context) =>
      _DestinationBox(onPaint);

  @override
  void updateRenderObject(BuildContext context, _DestinationBox renderObject) {
    renderObject.onPaint = onPaint;
  }
}

class _DestinationBox extends RenderProxyBox {
  _DestinationBox(this.onPaint);
  VoidCallback onPaint;

  @override
  void paint(PaintingContext context, Offset offset) {
    super.paint(context, offset);
    onPaint();
  }
}
