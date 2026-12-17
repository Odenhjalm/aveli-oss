String courseStageLabel(int groupPosition) {
  if (groupPosition <= 0) {
    return 'Introduktion';
  }
  return 'Steg $groupPosition';
}
