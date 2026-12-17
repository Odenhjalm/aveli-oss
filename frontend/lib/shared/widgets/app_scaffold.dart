import 'dart:math' as math;

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/bootstrap/safe_media.dart';
import 'package:aveli/shared/media/runtime/ambient_media_shell_host.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/navigation/app_chrome_navigation.dart';
import 'package:aveli/shared/widgets/background_layer.dart';
import 'package:aveli/shared/widgets/brand_header.dart';
import 'package:aveli/shared/widgets/learner_room_container.dart';
import 'package:aveli/shared/widgets/main_menu_button.dart';
import 'package:aveli/widgets/base_page.dart';

import 'go_router_back_button.dart';

String? _lastAppScaffoldAmbientWrapSignature;

String _appScaffoldLifecycleValue(Object? value) {
  if (value == null) return 'null';
  if (value is String) {
    final escaped = value
        .replaceAll('\\', r'\\')
        .replaceAll('\r', r'\r')
        .replaceAll('\n', r'\n')
        .replaceAll('\t', r'\t')
        .replaceAll(' ', '_');
    return escaped.isEmpty ? '<empty>' : escaped;
  }
  return value.toString();
}

void _logAppScaffoldLifecycle(String event, Map<String, Object?> fields) {
  if (!kDebugMode) return;
  final details = fields.entries
      .map((entry) => '${entry.key}=${_appScaffoldLifecycleValue(entry.value)}')
      .join(' ');
  debugPrint('[AveliEditorLifecycle] event=$event $details');
}

void _logAppScaffoldAmbientWrap({
  required BuildContext context,
  required String title,
  required bool useBasePage,
  required Widget body,
}) {
  if (!kDebugMode) return;
  GoRouterState? routeState;
  try {
    routeState = GoRouterState.of(context);
  } on Object {
    routeState = null;
  }
  final signature = <Object?>[
    routeState?.name,
    RoutePath.diagnosticLocation(routeState?.uri.toString()),
    title,
    useBasePage,
    body.runtimeType,
  ].join('|');
  if (_lastAppScaffoldAmbientWrapSignature == signature) {
    return;
  }
  _lastAppScaffoldAmbientWrapSignature = signature;
  _logAppScaffoldLifecycle('app_scaffold.ambient_body_wrap', <String, Object?>{
    'routeName': routeState?.name,
    'routeUri': RoutePath.diagnosticLocation(routeState?.uri.toString()),
    'title': title,
    'useBasePage': useBasePage,
    'bodyRuntimeType': body.runtimeType,
    'wrapsWithAmbientRoutePolicySync': true,
    'wrapsWithAmbientMediaShellHost': true,
  });
}

class AppScaffold extends StatelessWidget {
  final String title;
  final Widget? body;

  final Widget? sliverBody;

  final Widget? pinnedTrailing;
  final ScrollController? scrollController;
  final Key? scrollViewKey;
  final ScrollPhysics? scrollPhysics;
  final RefreshCallback? onRefresh;
  final List<Widget>? actions;
  final Widget? floatingActionButton;
  final Widget? bottomNavigationBar;
  final bool extendBody;
  final bool useBasePage;

  final bool disableBack;

  final VoidCallback? onBack;
  final FocusNode? backFocusNode;

  final double maxContentWidth;

  final EdgeInsetsGeometry contentPadding;

  final EdgeInsetsGeometry ambientMediaPadding;

  final bool neutralBackground;

  final Widget? background;

  final bool extendBodyBehindAppBar;

  final bool transparentAppBar;

  final Color? appBarForegroundColor;

  final double logoSize;
  final bool showHomeAction;

  const AppScaffold({
    super.key,
    required this.title,
    this.body,
    this.sliverBody,
    this.pinnedTrailing,
    this.scrollController,
    this.scrollViewKey,
    this.scrollPhysics,
    this.onRefresh,
    this.actions,
    this.floatingActionButton,
    this.bottomNavigationBar,
    this.extendBody = false,
    this.useBasePage = true,
    this.disableBack = false,
    this.onBack,
    this.backFocusNode,
    this.maxContentWidth = 860,
    this.contentPadding = const EdgeInsets.fromLTRB(16, 12, 16, 16),
    this.ambientMediaPadding = const EdgeInsets.fromLTRB(20, 8, 20, 10),
    this.neutralBackground = false,
    this.background,
    this.extendBodyBehindAppBar = false,
    this.transparentAppBar = true,
    this.appBarForegroundColor,
    this.logoSize = 150,
    this.showHomeAction = true,
  }) : assert((body == null) != (sliverBody == null)),
       assert(
         sliverBody != null ||
             (pinnedTrailing == null &&
                 scrollController == null &&
                 scrollViewKey == null &&
                 scrollPhysics == null &&
                 onRefresh == null),
       );

  @override
  Widget build(BuildContext context) {
    _logAppScaffoldAmbientWrap(
      context: context,
      title: title,
      useBasePage: useBasePage,
      body: body ?? sliverBody!,
    );
    final theme = Theme.of(context);
    final showBack = !disableBack;
    final fg = appBarForegroundColor ?? theme.colorScheme.onSurface;
    final backTooltip = MaterialLocalizations.of(context).backButtonTooltip;
    final computedActions = <Widget>[
      if (actions != null) ...actions!,
      if (showHomeAction)
        AppChromeNavIconButton(item: AppChromeNavItem.home, color: fg),
    ];
    final header = BrandHeader(
      title: title,
      mainMenu: MainMenuButton.forRoute(context),
      leading: showBack
          ? (onBack == null
                ? const GoRouterBackButton()
                : IconButton(
                    icon: const Icon(Icons.arrow_back_rounded),
                    tooltip: backTooltip,
                    onPressed: onBack,
                    focusNode: backFocusNode,
                  ))
          : null,
      actions: computedActions,
      onBrandTap: () => context.goNamed(AppRoute.landingRoot),
    );

    return Scaffold(
      backgroundColor: Colors.transparent,
      floatingActionButton: floatingActionButton,
      bottomNavigationBar: bottomNavigationBar,
      extendBody: extendBody,
      body: Stack(
        children: [
          if (neutralBackground)
            const Positioned.fill(child: ColoredBox(color: Color(0xFFFFFFFF)))
          else if (background != null)
            Positioned.fill(child: background!),
          if (!neutralBackground && background == null)
            const Positioned.fill(child: BackgroundLayer()),
          Center(
            child: ConstrainedBox(
              constraints: BoxConstraints(maxWidth: maxContentWidth),
              child: sliverBody != null
                  ? AmbientMediaRoutePolicySync(
                      child: AmbientMediaShellHost(
                        ambientPadding: ambientMediaPadding,
                        layoutBuilder: (context, sliver, ambientSlot) {
                          final scrollView = CustomScrollView(
                            key: scrollViewKey,
                            controller: scrollController,
                            primary: false,
                            physics: scrollPhysics,
                            paintOrder: SliverPaintOrder.firstIsTop,
                            slivers: [
                              PinnedHeaderSliver(
                                child: Column(
                                  mainAxisSize: MainAxisSize.min,
                                  children: [
                                    Listener(
                                      behavior: HitTestBehavior.opaque,
                                      child: header,
                                    ),
                                    _PinnedMediaLayout(
                                      ambient: ambientSlot,
                                      trailing: pinnedTrailing,
                                      trailingPadding: ambientMediaPadding
                                          .resolve(Directionality.of(context)),
                                    ),
                                  ],
                                ),
                              ),
                              SliverPadding(
                                padding: contentPadding,
                                sliver: sliver,
                              ),
                            ],
                          );
                          return MouseRegion(
                            cursor: SystemMouseCursors.basic,
                            child: onRefresh == null
                                ? scrollView
                                : RefreshIndicator(
                                    onRefresh: onRefresh!,
                                    child: scrollView,
                                  ),
                          );
                        },
                        child: sliverBody!,
                      ),
                    )
                  : Column(
                      children: [
                        header,
                        Expanded(
                          child: AmbientMediaRoutePolicySync(
                            child: AmbientMediaShellHost(
                              ambientPadding: ambientMediaPadding,
                              child: LearnerRoomContainerGate(
                                child: Padding(
                                  padding: contentPadding,
                                  child: useBasePage
                                      ? BasePage(
                                          logoSize: logoSize,
                                          child: body!,
                                        )
                                      : body!,
                                ),
                              ),
                            ),
                          ),
                        ),
                      ],
                    ),
            ),
          ),
        ],
      ),
    );
  }
}

class _PinnedMediaLayout extends MultiChildRenderObjectWidget {
  _PinnedMediaLayout({
    required Widget? ambient,
    required Widget? trailing,
    required this.trailingPadding,
  }) : hasAmbient = ambient != null,
       hasTrailing = trailing != null,
       super(
         children: [
           KeyedSubtree(
             key: const ValueKey('pinned-media-slot'),
             child: ambient ?? const SizedBox.shrink(),
           ),
           KeyedSubtree(
             key: const ValueKey('pinned-trailing-slot'),
             child: trailing ?? const SizedBox.shrink(),
           ),
         ],
       );

  final bool hasAmbient;
  final bool hasTrailing;
  final EdgeInsets trailingPadding;

  @override
  RenderObject createRenderObject(BuildContext context) =>
      _RenderPinnedMediaLayout(
        hasAmbient: hasAmbient,
        hasTrailing: hasTrailing,
        trailingPadding: trailingPadding,
      );

  @override
  void updateRenderObject(
    BuildContext context,
    _RenderPinnedMediaLayout renderObject,
  ) {
    renderObject.update(
      hasAmbient: hasAmbient,
      hasTrailing: hasTrailing,
      trailingPadding: trailingPadding,
    );
  }
}

class _PinnedMediaParentData extends ContainerBoxParentData<RenderBox> {}

class _RenderPinnedMediaLayout extends RenderBox
    with
        ContainerRenderObjectMixin<RenderBox, _PinnedMediaParentData>,
        RenderBoxContainerDefaultsMixin<RenderBox, _PinnedMediaParentData> {
  _RenderPinnedMediaLayout({
    required bool hasAmbient,
    required bool hasTrailing,
    required EdgeInsets trailingPadding,
  }) : _hasAmbient = hasAmbient,
       _hasTrailing = hasTrailing,
       _trailingPadding = trailingPadding;

  static const _minimumAmbientWidth = 420.0;
  static const _horizontalGap = 16.0;

  bool _hasAmbient;
  bool _hasTrailing;
  EdgeInsets _trailingPadding;

  void update({
    required bool hasAmbient,
    required bool hasTrailing,
    required EdgeInsets trailingPadding,
  }) {
    if (_hasAmbient == hasAmbient &&
        _hasTrailing == hasTrailing &&
        _trailingPadding == trailingPadding) {
      return;
    }
    _hasAmbient = hasAmbient;
    _hasTrailing = hasTrailing;
    _trailingPadding = trailingPadding;
    markNeedsLayout();
  }

  @override
  void setupParentData(RenderBox child) {
    if (child.parentData is! _PinnedMediaParentData) {
      child.parentData = _PinnedMediaParentData();
    }
  }

  Size _layout(BoxConstraints constraints, {required bool dry}) {
    assert(constraints.hasBoundedWidth);
    final width = constraints.maxWidth;
    final ambient = firstChild!;
    final trailing = lastChild!;

    Size measure(RenderBox child, BoxConstraints childConstraints) {
      if (dry) return child.getDryLayout(childConstraints);
      child.layout(childConstraints, parentUsesSize: true);
      return child.size;
    }

    final trailingSize = measure(
      trailing,
      _hasTrailing
          ? BoxConstraints(
              maxWidth: math.max(0, width - _trailingPadding.horizontal),
            )
          : BoxConstraints.tight(Size.zero),
    );
    final remainingWidth =
        width - trailingSize.width - _trailingPadding.right - _horizontalGap;
    final sideBySide =
        _hasAmbient && _hasTrailing && remainingWidth >= _minimumAmbientWidth;
    final ambientSize = measure(
      ambient,
      _hasAmbient
          ? BoxConstraints.tightFor(width: sideBySide ? remainingWidth : width)
          : BoxConstraints.tight(Size.zero),
    );
    final trailingTop = _hasTrailing
        ? (sideBySide ? 0.0 : ambientSize.height) + _trailingPadding.top
        : 0.0;
    if (!dry) {
      (ambient.parentData! as _PinnedMediaParentData).offset = Offset.zero;
      (trailing.parentData! as _PinnedMediaParentData).offset = Offset(
        math.max(0, width - _trailingPadding.right - trailingSize.width),
        trailingTop,
      );
    }
    return constraints.constrain(
      Size(
        width,
        math.max(
          ambientSize.height,
          _hasTrailing
              ? trailingTop + trailingSize.height + _trailingPadding.bottom
              : 0,
        ),
      ),
    );
  }

  @override
  Size computeDryLayout(BoxConstraints constraints) =>
      _layout(constraints, dry: true);

  @override
  void performLayout() {
    size = _layout(constraints, dry: false);
  }

  @override
  void paint(PaintingContext context, Offset offset) =>
      defaultPaint(context, offset);

  @override
  bool hitTestChildren(BoxHitTestResult result, {required Offset position}) =>
      defaultHitTestChildren(result, position: position);
}

class FullBleedBackground extends ConsumerWidget {
  const FullBleedBackground({
    super.key,
    this.background = UiBackgroundRenderInputKey.defaultBackground,
    this.alignment = Alignment.center,
    this.yOffset = 0,
    this.scale = 1.0,
    this.topOpacity = 0.0,
    this.sideVignette = 0.0,
    this.overlayColor,
    this.child,
    this.focalX,
    this.pixelNudgeX = 0.0,
  });

  final UiBackgroundRenderInputKey background;
  final Alignment alignment;
  final double yOffset;
  final double scale;
  final double topOpacity;
  final double sideVignette;
  final Color? overlayColor;
  final Widget? child;
  final double? focalX;

  final double pixelNudgeX;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final backgroundInput = ref.watch(
      uiBackgroundRenderInputProvider(background),
    );
    return backgroundInput.when(
      data: (input) => _ResolvedFullBleedBackground(
        image: NetworkImage(input.resolvedUrl),
        alignment: alignment,
        yOffset: yOffset,
        scale: scale,
        topOpacity: topOpacity,
        sideVignette: sideVignette,
        overlayColor: overlayColor,
        focalX: focalX,
        pixelNudgeX: pixelNudgeX,
        child: child,
      ),
      loading: () => const ColoredBox(color: Colors.black),
      error: (error, stackTrace) {
        _logRenderInputFallback('FullBleedBackground', error, stackTrace);
        return const ColoredBox(color: Colors.black);
      },
    );
  }
}

void _logRenderInputFallback(
  String surface,
  Object error,
  StackTrace stackTrace,
) {
  if (!kDebugMode) return;
  debugPrint(
    '[AveliFirstFrameDio] event=render_input_fallback '
    'surface=$surface error=${error.runtimeType}',
  );
  debugPrint(stackTrace.toString());
}

class _ResolvedFullBleedBackground extends StatefulWidget {
  const _ResolvedFullBleedBackground({
    required this.image,
    required this.alignment,
    required this.yOffset,
    required this.scale,
    required this.topOpacity,
    required this.sideVignette,
    required this.pixelNudgeX,
    this.overlayColor,
    this.child,
    this.focalX,
  });

  final ImageProvider<Object> image;
  final Alignment alignment;
  final double yOffset;
  final double scale;
  final double topOpacity;
  final double sideVignette;
  final Color? overlayColor;
  final Widget? child;
  final double? focalX;
  final double pixelNudgeX;

  @override
  State<_ResolvedFullBleedBackground> createState() =>
      _ResolvedFullBleedBackgroundState();
}

class _ResolvedFullBleedBackgroundState
    extends State<_ResolvedFullBleedBackground> {
  Size? _imageSize;
  ImageStream? _imageStream;
  ImageStreamListener? _listener;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _resolveImage();
  }

  @override
  void didUpdateWidget(covariant _ResolvedFullBleedBackground oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!identical(oldWidget.image, widget.image)) {
      _resolveImage(force: true);
    }
  }

  @override
  void dispose() {
    _detachImageStream();
    super.dispose();
  }

  void _resolveImage({bool force = false}) {
    final config = createLocalImageConfiguration(context);
    final stream = widget.image.resolve(config);

    if (!force && identical(stream.key, _imageStream?.key)) {
      return;
    }

    _detachImageStream();
    _imageStream = stream;
    _listener = ImageStreamListener((info, _) {
      final size = Size(
        info.image.width.toDouble(),
        info.image.height.toDouble(),
      );
      if (_imageSize != size && mounted) {
        setState(() => _imageSize = size);
      }
    });
    _imageStream?.addListener(_listener!);
  }

  void _detachImageStream() {
    if (_imageStream != null && _listener != null) {
      _imageStream!.removeListener(_listener!);
    }
    _imageStream = null;
    _listener = null;
  }

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        if (SafeMedia.enabled) {
          SafeMedia.markBackground();
        }
        final backgroundLayer = _buildBackgroundLayer(constraints);

        return Stack(
          fit: StackFit.expand,
          children: [
            const ColoredBox(color: Colors.black),
            backgroundLayer,
            if (widget.sideVignette > 0) const _SideVignette(),
            if (widget.topOpacity > 0)
              IgnorePointer(
                child: Opacity(
                  opacity: widget.topOpacity.clamp(0.0, 1.0),
                  child: const DecoratedBox(
                    decoration: BoxDecoration(
                      gradient: LinearGradient(
                        begin: Alignment.topCenter,
                        end: Alignment.bottomCenter,
                        colors: [Colors.black54, Colors.transparent],
                      ),
                    ),
                  ),
                ),
              ),
            if (widget.overlayColor != null)
              Container(color: widget.overlayColor),
            if (widget.child != null) widget.child!,
          ],
        );
      },
    );
  }

  Widget _buildBackgroundLayer(BoxConstraints constraints) {
    final maxWidth = constraints.maxWidth.isFinite
        ? constraints.maxWidth
        : MediaQuery.of(context).size.width;
    final maxHeight = constraints.maxHeight.isFinite
        ? constraints.maxHeight
        : MediaQuery.of(context).size.height;
    final cacheWidth = SafeMedia.cacheDimension(context, maxWidth, max: 640);

    if (_imageSize == null || widget.focalX == null) {
      if (SafeMedia.enabled) {
        return Transform.translate(
          offset: Offset(0, widget.yOffset),
          child: Transform.scale(
            scale: widget.scale,
            child: Image(
              image: SafeMedia.resizedProvider(
                widget.image,
                cacheWidth: cacheWidth,
                cacheHeight: null,
              ),
              fit: BoxFit.cover,
              alignment: widget.alignment,
              filterQuality: SafeMedia.filterQuality(full: FilterQuality.high),
              gaplessPlayback: true,
            ),
          ),
        );
      }
      return Transform.translate(
        offset: Offset(0, widget.yOffset),
        child: Transform.scale(
          scale: widget.scale,
          child: DecoratedBox(
            decoration: BoxDecoration(
              image: DecorationImage(
                image: widget.image,
                fit: BoxFit.cover,
                alignment: widget.alignment,
                filterQuality: SafeMedia.filterQuality(
                  full: FilterQuality.high,
                ),
              ),
            ),
          ),
        ),
      );
    }

    final imgWidth = _imageSize!.width;
    final imgHeight = _imageSize!.height;
    final coverScale = math.max(maxWidth / imgWidth, maxHeight / imgHeight);
    final scaled = coverScale * widget.scale;
    final displayedWidth = imgWidth * scaled;
    final displayedHeight = imgHeight * scaled;

    final focal = widget.focalX!.clamp(0.0, 1.0);
    final dx = (maxWidth / 2) - (focal * displayedWidth) + widget.pixelNudgeX;

    return OverflowBox(
      minWidth: displayedWidth,
      maxWidth: displayedWidth,
      minHeight: displayedHeight,
      maxHeight: displayedHeight,
      alignment: Alignment.topLeft,
      child: Transform.translate(
        offset: Offset(dx, widget.yOffset),
        child: Image(
          image: SafeMedia.resizedProvider(
            widget.image,
            cacheWidth: cacheWidth,
            cacheHeight: null,
          ),
          width: displayedWidth,
          height: displayedHeight,
          fit: BoxFit.cover,
          alignment: Alignment.center,
          filterQuality: SafeMedia.filterQuality(full: FilterQuality.high),
          gaplessPlayback: true,
        ),
      ),
    );
  }
}

class _SideVignette extends StatelessWidget {
  const _SideVignette();

  @override
  Widget build(BuildContext context) {
    return IgnorePointer(
      child: DecoratedBox(
        decoration: BoxDecoration(
          gradient: LinearGradient(
            begin: Alignment.centerLeft,
            end: Alignment.centerRight,
            colors: [
              Colors.black.withValues(alpha: .10),
              Colors.transparent,
              Colors.transparent,
              Colors.black.withValues(alpha: .10),
            ],
            stops: const [0.0, .18, .82, 1.0],
          ),
        ),
      ),
    );
  }
}
