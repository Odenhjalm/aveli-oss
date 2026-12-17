enum MetaPixelDispatch {
  sent,

  held,

  dropped;

  bool get claimedEventId => this != MetaPixelDispatch.dropped;
}
