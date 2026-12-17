  const cardSizes = '(max-width: 760px) calc(50vw - 24px), (max-width: 920px) calc(50vw - 174px), (max-width: 1150px) calc(33.33vw - 120px), (max-width: 1449px) calc(33.33vw - 148px), 245px';
  const detailSizes = '(max-width: 760px) calc(50vw - 33px), 215px';
  const candidates = image => image.small + ' 384w, ' + image.large + ' 640w';

  function setPreview(img, image, sizes) {
    img.sizes = sizes;
    img.srcset = candidates(image);
    img.src = image.small;
  }

  function setZoom(image, source) {
    const enlarged = $('enlarged-image');
    const preview = source.currentSrc.endsWith('/' + image.large) ? image.large : image.small;
    enlarged.style.background = 'center / contain no-repeat url("' + preview + '")';
    enlarged.fetchPriority = 'high';
    enlarged.src = image.zoom;
  }
