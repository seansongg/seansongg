/* Language switch (Korean built in; other languages add themselves from their own file, e.g. i18n-es.js).
   The page is written in English; this file swaps visible text for the chosen language by exact match (plus a few
   patterns for numbers), and watches the page so text added later is translated too. The English
   original is kept, so switching back is exact. Values the app reads stay English: a chip keeps its
   English text in data-en, an <option> without a value gets its English text as the value, and
   prompts, scripts and file names are never touched. */
(() => {
  const KO = {
    'AI video studio': 'AI 영상 스튜디오', 'Aurum': '아우름', 'Creative AI studio': '크리에이티브 AI 스튜디오',
    'Templates': '템플릿', 'Dance & motion': '댄스·모션', 'Images': '이미지', 'Audio': '오디오', 'Video': '영상',
    'Edit a video': '영상 편집', 'Brand kit': '브랜드 키트', 'Task type': '작업 종류',
    // templates
    'Pick a finished flow, fill a few fields and it runs every step on its own: shots, edit, sound, formats. Each step lands in the library, so you can redo any part.':
      '완성된 흐름을 고르고 몇 칸만 채우면 샷, 편집, 사운드, 포맷까지 알아서 진행해요. 단계마다 라이브러리에 남아서 어느 부분이든 다시 만들 수 있어요.',
    'Product launch film': '제품 런칭 영상', 'about 14 s, 9:16 + 1:1 + 16:9': '약 14초, 9:16 + 1:1 + 16:9',
    'Three moving shots from one product photo, edited together with music and a voiceover line, delivered in three formats. Optional language versions.':
      '제품 사진 한 장으로 움직이는 샷 3개를 만들고, 음악과 내레이션을 붙여 세 가지 비율로 납품해요. 언어 버전도 선택할 수 있어요.',
    'Social 3-cut': '소셜 3컷', 'about 12 s, 9:16 + 4:5': '약 12초, 9:16 + 4:5',
    'Three quick shots from three prompts, cut on the beat to a music bed.': '프롬프트 3개로 짧은 샷 3개를 만들어 음악 비트에 맞춰 잘라요.',
    'Dance challenge': '댄스 챌린지', 'the dance segment, 9:16': '댄스 구간 길이, 9:16',
    'A person from one photo performs a dance from a reference video, with the song. Runs a 3-second test first so a rejected clip costs little.':
      '사진 속 인물이 레퍼런스 영상의 춤을 노래와 함께 춰요. 먼저 3초 테스트를 돌려서 거절돼도 비용이 적어요.',
    'Lookbook stills': '룩북 이미지', '4 images': '이미지 4장',
    'The same product or person in up to four scenes, consistent across all of them. Optional 2× upscale.':
      '같은 제품이나 인물을 최대 4개 장면에 일관되게 담아요. 2배 업스케일도 선택할 수 있어요.',
    'Talking-head localisation': '인터뷰 영상 현지화', 'one dub per language': '언어마다 더빙 1개',
    'Someone speaking to camera, dubbed into several languages in their own voice.': '카메라를 보고 말하는 영상을 본인 목소리 그대로 여러 언어로 더빙해요.',
    'Run template': '템플릿 실행',
    'Amazon listing kit': '아마존 리스팅 키트', 'up to 5 images, 2000 x 2000': '이미지 최대 5장, 2000 x 2000',
    'From one real product photo: main image on pure white, benefits, lifestyle, how-to steps and size images in your brand fonts and logo, with a rules and wording check.':
      '실제 제품 사진 한 장으로 순백 배경 메인 이미지, 혜택, 라이프스타일, 사용법, 사이즈 이미지를 브랜드 폰트와 로고로 만들고, 규정과 문구를 검사해요.',
    'Listing images': '리스팅 이미지', 'Headline font': '헤드라인 폰트', 'Text font': '본문 폰트', 'Use built-in': '기본 폰트 쓰기',
    'Cormorant Garamond (built in)': 'Cormorant Garamond (기본)', 'Jost (built in)': 'Jost (기본)', 'Text colour': '글자색',
    'Fonts and colours for Amazon listing images. Empty font slots use Cormorant Garamond (headlines) and Jost (text).': '아마존 리스팅 이미지의 폰트와 색이에요. 폰트를 비워두면 Cormorant Garamond(헤드라인)와 Jost(본문)를 써요.',
    'People in the scenes': '장면 속 인물', 'Who': '누구', 'Age': '나이', 'Anyone': '상관없음', 'Men': '남성', 'Women': '여성', 'Men and women': '남녀 모두', 'Any': '상관없음',
    '30s to 40s': '30~40대', '50 and over': '50대 이상', 'Not set': '설정 안 함', 'Refined, well groomed': '세련되고 깔끔하게', 'Relaxed casual': '편안한 캐주얼',
    'Minimal, monochrome': '미니멀, 모노톤', 'Active, sporty': '활동적, 스포티', 'Outdoorsy, rugged': '아웃도어, 러프하게', 'More about them': '추가 설명',
    'Who appears in generated scenes, hands included. Set it once for the brand; a template can override it for one run.': '생성 장면에 나오는 인물이에요(손 포함). 브랜드에 한 번 정해두면 되고, 템플릿에서 한 번만 바꿀 수도 있어요.',
    'Change in brand kit': '브랜드 키트에서 바꾸기', 'Not set: the model picks who appears.': '설정 안 됨: 모델이 알아서 정해요.',
    'Product photo (real photo, plain background)': '제품 사진 (실제 사진, 단색 배경)',
    'What the product is': '제품 설명', 'Product photo': '제품 사진',
    'Benefits, one per line (Title: what it does)': '혜택, 한 줄에 하나씩 (제목: 설명)',
    'Benefits headline': '혜택 헤드라인',
    'Benefits footer line (optional)': '혜택 아래 문구 (선택)',
    'Lifestyle headline': '라이프스타일 헤드라인',
    'Lifestyle line (optional)': '라이프스타일 문구 (선택)',
    'Lifestyle photo (optional: generated if empty)': '라이프스타일 사진 (선택: 비우면 생성)',
    'How-to headline': '사용법 헤드라인',
    'How-to line under the headline (optional)': '사용법 헤드라인 아래 문구 (선택)',
    'How-to steps, one per line (3)': '사용법 단계, 한 줄에 하나씩 (3개)',
    'How-to closing line (optional)': '사용법 마무리 문구 (선택)',
    'Small print under the steps (optional)': '단계 아래 작은 글씨 (선택)',
    'Size, W x D x H': '크기, 가로 x 깊이 x 높이',
    'Photo for the size image (closed, front-on; optional)': '사이즈 이미지용 사진 (닫힌 상태, 정면; 선택)',
    'Size headline (optional)': '사이즈 헤드라인 (선택)',
    'Generate the lifestyle and step scenes (about 7 credits each)': '라이프스타일과 사용법 장면 생성 (장당 약 7크레딧)',
    "Look for generated scenes (optional; a moodboard's look notes are added too)": '생성 장면의 룩 (선택; 무드보드 룩 노트도 함께 적용)',
    'Choose a file': '파일 선택',
    '(required)': '(필수)',
    'Layouts and checks (local)': '레이아웃과 검사 (로컬)',
    'Editing, mixing and formats are free (done on this machine).': '편집, 믹스, 포맷 변환은 무료예요 (이 컴퓨터에서 처리).',
    'The real photo becomes the main image on pure white.': '실제 사진으로 순백 배경 메인 이미지를 만들어요.',
    'Benefits image': '혜택 이미지',
    'Your photo with up to four numbered benefits.': '제품 사진과 번호 붙은 혜택 최대 4개.',
    'Lifestyle image': '라이프스타일 이미지',
    'A scene with a headline. Add a photo or let the studio make one.': '장면 사진과 헤드라인. 사진을 넣거나 스튜디오가 만들게 하세요.',
    'How-to image': '사용법 이미지',
    'Three numbered steps with pictures.': '사진과 함께 번호 붙은 3단계.',
    'Size image': '사이즈 이미지',
    'The product cut out with its measurements.': '제품을 잘라내고 치수를 표시해요.',
    'Scenes and people': '장면과 인물',
    'Only used when the studio generates pictures.': '스튜디오가 사진을 생성할 때만 쓰여요.',
    'Details': '입력',
    'Required': '필수',
    'Make it': '만들기',
    'Ready to run': '실행 준비 완료',
    'Listing review': '리스팅 검토',
    'Review listing': '리스팅 검토',
    'Download all (ZIP)': '전체 다운로드 (ZIP)',
    'Checks': '검사',
    'Text': '문구',
    'Update this image · free': '이 이미지 다시 만들기 · 무료',
    'Download this image': '이 이미지 다운로드',
    'New picture · ~7 cr': '새 사진 · 약 7크레딧',
    'Fix part': '부분 수정', "Some steps show the product closed, but the card has no photo of the whole product closed: add one (label it 'box closed'), or pictures copy the open photo and show the inside where it should be hidden.": "닫힌 장면이 있는데 카드에 제품 전체가 닫힌 사진이 없어요. 한 장 추가하세요('box closed'로 표시). 없으면 열린 사진을 따라 그려서 가려져야 할 안쪽이 보여요.", 'Pick a colour': '색 뽑기', 'Colours measured from the photos, one per line': '사진에서 측정한 색, 한 줄에 하나', '(part = #hex; use Pick a colour on a photo)': '(부위 = #색상코드, 사진의 "색 뽑기" 사용)', 'What happens in this shot': '이 샷에서 일어나는 일', 'Check the shot wording': '샷 문장 점검',
    'Describing loose or hanging hardware makes the model invent it (a hanging U-shaped loop, 2026-12-08). Say what happens and let the open-product photo show the hardware.': '풀리거나 매달린 부품을 문장으로 묘사하면 AI가 지어내요(매달린 U자 고리, 2026-12-08). 일어나는 일만 쓰고 부품 모양은 열린 제품 사진에 맡기세요.',
    "One still can't both close and fasten: it shows a half-closed lid with the latch done up. Make the still the closed lid with the hand on the latch (the clip can show the press).": '정지 이미지 한 장에 닫기와 잠그기를 같이 담을 수 없어요. 뚜껑이 덜 닫힌 채 래치가 잠긴 그림이 나와요. 뚜껑이 닫힌 상태에서 손이 래치에 있는 장면으로 하세요(누르는 동작은 영상으로).',
    'A still shows one moment. Split a sequence of actions into separate shots.': '정지 이미지는 한 순간이에요. 여러 동작은 샷을 나누세요.', 'Finish: voice, captions, languages, shapes': '마무리: 보이스·자막·언어·비율', 'Finish the video': '영상 마무리', 'Watch the finished video': '완성본 보기',
    "The video's own sound": '원래 영상 소리', 'Decide for me': '자동으로 결정', 'Remove it': '빼기', 'Keep it quietly under': '작게 깔기', 'Keep it as it is': '그대로 두기',
    'What the voice says over the video (leave empty for music only)': '영상 위에 나올 내레이션 (음악만 넣으려면 비워두세요)',
    "This video already has a voiceover: remove its sound so two voices don't talk at once.": '이 영상에는 이미 내레이션이 있어요. 두 목소리가 겹치지 않게 원래 소리를 빼세요.',
    'Voiceover with brand words said right, music under it, the sound set to the level platforms play at, captions, other languages and other shapes. Only the voices and music cost credits.':
      '브랜드 단어를 정확히 읽는 내레이션, 그 아래 음악, 플랫폼 기준 음량, 자막, 다른 언어와 비율까지. 크레딧은 목소리와 음악에만 들어요.', 'Found automatically · check': '자동으로 찾음 · 확인', 'Find with Claude · ~$0.02': 'Claude로 찾기 · 약 $0.02', 'Find the product in this still with Claude for about $0.02?': 'Claude로 이 이미지에서 제품을 찾을까요? 약 $0.02가 들어요.',
    "Finding the product with Claude needs Claude on this computer; mark it by hand meanwhile.": 'Claude로 찾으려면 이 컴퓨터에 Claude 설정이 필요해요. 그동안은 직접 표시하세요.', "Claude couldn't find the product either; mark it by hand.": 'Claude도 제품을 찾지 못했어요. 직접 표시하세요.', 'Follow the product (crop only where it stays whole)': '제품 따라가기 (제품이 다 보일 때만 자르기)', 'Also as': '추가 비율',
    'follows the product': '제품을 따라감', 'whole picture on a blurred fill': '흐린 배경 위 전체 화면', 'as made': '원본 그대로', 'Same shape as the film.': '원본과 같은 비율이에요.',
    "The product's place in the film isn't known (mark it on each shot), so the whole picture is shown on a blurred fill rather than risk cutting it.": '영상 속 제품 위치를 몰라서(샷마다 제품 위치를 표시하세요), 제품이 잘리지 않도록 흐린 배경 위에 전체 화면을 보여줘요.',
    "The product couldn't be followed reliably through the whole film, so the whole picture is shown on a blurred fill rather than risk cutting it.": '영상 내내 제품을 확실하게 따라가지 못해서, 제품이 잘리지 않도록 흐린 배경 위에 전체 화면을 보여줘요.',
    "The product's place is known for only part of the film, so the whole picture is shown on a blurred fill.": '영상 일부에서만 제품 위치를 알아서, 흐린 배경 위에 전체 화면을 보여줘요.',
    "The product is bigger than this shape's frame at some point, so the whole picture is shown on a blurred fill instead of cutting it.": '어느 순간 제품이 이 비율의 화면보다 커서, 자르지 않고 흐린 배경 위에 전체 화면을 보여줘요.', 'Check clips made before the motion check · free': '움직임 검사 이전에 만든 클립도 검사 · 무료', 'Camera moves by model': '모델별 카메라 무빙', 'Camera move': '카메라 무빙', 'Clips': '클립', 'Motion problems': '움직임 문제', 'Shape change': '형태 변화', 'Jump': '튐',
    'Avoid': '피하기', 'Fine': '괜찮음', 'Too few clips': '클립 부족', 'No checked clips yet.': '검사된 클립이 아직 없어요.', 'Unstated': '명시 안 됨', 'Orbit': '오빗', 'Tilt / crane': '틸트·크레인', 'Slide / track': '슬라이드·트래킹', 'Macro': '매크로', 'Top-down': '탑다운',
    'From the motion check on every clip. A move is called "Avoid" only with at least 5 clips and a clearly high problem rate.': '모든 클립의 움직임 검사 결과로 계산해요. 클립이 5개 이상이고 문제 비율이 확실히 높을 때만 "피하기"로 표시해요.', 'Language versions': '언어 버전', 'Add a language': '언어 추가', 'Translate with Claude · ~$0.02': 'Claude로 번역 · 약 $0.02', 'Watch': '보기',
    'What the voice says in this language': '이 언어로 나올 내레이션', 'Add the languages first.': '먼저 언어를 추가하세요.', 'Voiceover, music and captions': '보이스오버·음악·자막', 'What the voice says over the film': '영상 위에 나올 내레이션', 'Music under the voice': '내레이션 아래 음악', 'Captions': '자막', 'Finish the film': '영상 마무리', 'Watch the finished film': '완성본 보기', 'Captions (SRT)': '자막 파일 (SRT)', 'Said as': '실제 발음',
    'Making the voice and music, then mixing…': '목소리와 음악을 만든 뒤 믹싱하는 중…', 'How the voice says brand words': '브랜드 단어 발음', '(one per line: written = said)': '(한 줄에 하나: 표기 = 발음)',
    'Write a voiceover script or add music.': '내레이션을 쓰거나 음악을 추가하세요.', 'Join the clips into a film first.': '먼저 클립을 이어 영상을 만드세요.',
    "This computer's ffmpeg can't draw captions; the SRT file is ready to upload instead.": '이 컴퓨터의 ffmpeg는 자막을 입힐 수 없어요. 대신 SRT 파일을 올리세요.', 'Another clip': '클립 하나 더', "That shot isn't approved, or its clips are still being made.": '승인되지 않은 샷이거나 클립을 아직 만드는 중이에요.', 'Approve at least one keyframe first.': '먼저 키프레임을 하나 이상 승인하세요.', 'Storyboard film': '스토리보드 영상', '2 to 8 shots, keyframes first': '2~8샷, 키프레임 먼저', 'Open storyboard': '스토리보드 열기', 'Storyboard': '스토리보드',
    'Check every still first. Only approved stills are turned into motion.': '먼저 정지 이미지를 하나씩 확인하세요. 승인한 이미지만 영상으로 만들어요.',
    'Clips per shot': '샷당 클립 수', 'Animate approved shots': '승인한 샷 영상화', 'Every approved shot has a clip. For another, use Another clip on that shot.': '승인한 샷은 모두 클립이 있어요. 더 만들려면 그 샷의 "클립 하나 더"를 누르세요.', 'Join the picked clips': '고른 클립 이어붙이기', 'Watch the film': '완성 영상 보기', 'Joining…': '잇는 중…',
    'Approve this still': '이 이미지 승인', 'Approved · undo': '승인됨 · 취소', 'Another still · ~7 cr': '이미지 하나 더 · 약 7크레딧', 'Auto (picks the model for the shot)': '자동 (샷에 맞는 모델 선택)', 'Model choice': '모델 선택 기준', 'Best value': '가성비', 'Safest': '안전 우선', 'Cheapest': '최저가', 'Compare with the next-best model': '2순위 모델로도 만들어 비교', 'Also make one take on the next-best model, to compare': '2순위 모델로도 1개 만들어 비교', 'A calm shot: the cheapest model that does it well.': '움직임이 적은 샷이라, 잘 만들면서 가장 싼 모델을 골랐어요.', 'The only model set up that can make this shot.': '이 샷을 만들 수 있는 모델이 이것뿐이에요.',
    'Looks right': '제대로 나옴', "Something's wrong": '뭔가 이상함', 'You said it looks right': '확인 결과: 제대로 나옴', 'You said: something is wrong': '확인 결과: 이상함', 'What is wrong? (e.g. the key sticks to the fingers). The studio learns from it when it picks models.': '무엇이 이상한가요? (예: 키가 손가락에 붙어 있음) 모델을 고를 때 이 판단을 반영해요.',
    'Free: camera move on the still': '무료: 스틸에 카메라 움직임', 'Camera move on the still (free, made here)': '스틸에 카메라 움직임 (무료, 여기서 제작)', "Free: the approved still is moved like a camera, so the product can't change; nothing in the picture moves by itself.": '무료: 승인한 스틸을 카메라처럼 움직여요. 제품이 변할 일이 없고, 화면 속 물체가 스스로 움직이지는 않아요.', 'The product fills the frame, so the camera moves less than usual to keep it whole.': '제품이 화면을 꽉 채워서, 제품이 잘리지 않게 카메라를 평소보다 덜 움직였어요.', "There's no room to slide without cutting the product, so the camera pushes in instead.": '제품을 자르지 않고 옆으로 움직일 공간이 없어서, 대신 밀고 들어가요.', "There's no room to tilt without cutting the product, so the camera pushes in instead.": '제품을 자르지 않고 위아래로 움직일 공간이 없어서, 대신 밀고 들어가요.', 'Free: the still is moved like a camera on this computer.': '무료: 이 컴퓨터에서 스틸을 카메라처럼 움직여요.', 'A camera move on a still runs 2 to 15 seconds.': '스틸 카메라 움직임은 2~15초로 만들 수 있어요.',
    'Start from a direction preset': '연출 프리셋으로 시작', 'Fill the shots and look': '샷과 룩 채우기', 'Where (optional), e.g. a kitchen counter': '장소 (선택), 예: 주방 조리대', 'Direction': '연출', 'Replace the shots and look you wrote with the preset?': '작성한 샷과 룩을 프리셋으로 바꿀까요?', 'The shots vary in size, show a detail and end on the product.': '샷 크기가 다양하고, 디테일 샷이 있고, 제품으로 끝나요.', 'Premium product (4 shots)': '프리미엄 제품 (4샷)', 'Reveal (3 shots)': '공개 (3샷)', 'In its place (4 shots)': '생활 속 제품 (4샷)', 'Show fewer': '접기', 'Brand': '브랜드', 'New brand': '+ 새 브랜드', 'Name of the new brand': '새 브랜드 이름', 'Remove this brand kit?': '이 브랜드 키트를 지울까요?', 'No brand set up yet': '브랜드 미설정', 'Image': '이미지', '3 s test': '3초 테스트', 'Queued': '대기 중', 'Generating': '만드는 중', 'Your clip': '내 클립', 'Cover': '커버', 'Chapters': '챕터', 'Post text': '게시 문구', 'Made on this computer': '이 컴퓨터에서 만듦', 'Offline demo': '오프라인 데모', 'Imported video': '가져온 영상', 'Fix captions': '자막 고치기', 'Correct what the speech recognition got wrong. Saving makes the SRT, the captioned video and every vertical clip again, free; corrected names are learned for this brand\'s next recordings.': '음성 인식이 틀린 곳을 고치세요. 저장하면 SRT, 자막 입힌 영상, 세로 클립을 모두 다시 만들어요(무료). 고친 이름은 이 브랜드의 다음 녹화부터 반영돼요.', 'Save and make the clips again': '저장하고 클립 다시 만들기', 'Nothing changed.': '바뀐 곳이 없어요.', 'Making the captions and clips again…': '자막과 클립을 다시 만드는 중…', 'This run has no captions to correct.': '이 실행에는 고칠 자막이 없어요.', 'Words to spell right (names, products; optional)': '정확히 받아쓸 단어 (이름·제품, 선택)', 'Waiting: the video before this one is being made': '대기 중: 앞 영상을 만드는 중이에요', 'Caption style (your brand kit\'s font and colours)': '자막 스타일 (브랜드 키트의 글꼴과 색)', 'Clean: white with an outline': '깔끔하게: 흰 글씨에 외곽선', 'Word by word: the word being said lights up': '단어별 강조: 지금 말하는 단어에 색', 'Brand box: text on your brand colour': '브랜드 박스: 브랜드 색 박스 위 글씨', 'Captions in the vertical clips (kept clear of TikTok\'s and Reels\' buttons)': '세로 클립에 자막 넣기 (틱톡·릴스 버튼을 피해서)', 'Also Instagram: a feed version (4:5) and a Reels cover for each clip': '인스타그램도: 클립마다 피드용 4:5 버전과 릴스 커버', 'Post text: a caption and hashtags for each clip': '게시 문구: 클립마다 캡션과 해시태그', 'Thumbnails, Shorts, TikTok and Instagram': '썸네일·쇼츠·틱톡·인스타그램', 'Thumbnails: sharp, well-lit frames from the start, middle and end. Vertical clips: the liveliest moments, starting and ending on a sentence; one file works for Shorts, TikTok and Reels.': '썸네일: 앞·중간·끝에서 선명하고 밝은 장면. 세로 클립: 가장 생기 있는 순간을 문장 단위로 잘라요. 한 파일로 쇼츠·틱톡·릴스에 모두 올릴 수 있어요.', 'Post text for TikTok and Instagram': '틱톡·인스타그램 게시 문구', 'Post text (caption and hashtags for each clip)': '게시 문구 (클립별 캡션과 해시태그)', 'A caption for each clip; no word came up often enough for hashtags.': '클립마다 캡션을 넣었어요. 해시태그로 쓸 만큼 자주 나온 단어는 없어요.', 'Shorts from the best moments (3, picked for you)': '하이라이트 쇼츠 (가장 좋은 순간 3개 추천)', 'Shorts from the best moments': '하이라이트 쇼츠', 'Thumbnails and Shorts': '썸네일과 쇼츠', 'Thumbnails: sharp, well-lit frames from the start, middle and end. Shorts: the liveliest moments, starting and ending on a sentence.': '썸네일: 앞·중간·끝에서 선명하고 밝은 장면. 쇼츠: 가장 생기 있는 순간을 문장 단위로 시작하고 끝내요.', 'Cut filler words (um, uh, 음, 어)': '추임새 자르기 (음, 어, um, uh)', 'Zoom in on every other cut (jump-cut style)': '컷마다 번갈아 확대 (점프컷 스타일)', 'Recognise the speech (on this computer)': '말소리 인식 (이 컴퓨터에서)', 'Cut the silences and filler words': '무음과 추임새 자르기', 'End (s)': '끝 (초)', 'Start (s)': '시작 (초)', 'Epic': '웅장하게', 'Lo-fi': '로파이', 'Tech': '테크', 'Uplifting': '밝고 힘차게', 'Get yours': 'Get yours (갖기)', 'Order now': 'Order now (주문)', 'See how it works': 'See how it works (작동 방식)', 'Upscale every image 2×': '모든 이미지 2배 업스케일', 'It is a': '종류', 'person': '인물', 'product': '제품', 'YouTube edit': '유튜브 편집', 'your video, cut and packaged': '내 영상, 컷 편집부터 업로드 준비까지', 'Your recording with the silences cut out and the sound levelled for YouTube, captions from the speech, chapters for the description, three thumbnail candidates and a vertical Short. All made on this computer: no credits.': '무음 구간을 자르고 유튜브 기준으로 음량을 맞춘 영상, 말소리로 만든 자막, 설명란용 챕터, 썸네일 후보 3장, 세로 쇼츠까지. 모두 이 컴퓨터에서 만들어요: 크레딧 없음.', 'Your video': '내 영상', 'Cut out silences': '무음 구간 자르기', 'Silences to cut': '자를 무음 길이', 'Natural (0.7 s)': '자연스럽게 (0.7초)', 'Tight (0.4 s)': '타이트하게 (0.4초)', 'Only long pauses (1.2 s)': '긴 멈춤만 (1.2초)', 'Level the sound for YouTube (-14 LUFS)': '유튜브 음량 기준 맞추기 (-14 LUFS)', 'Captions from the speech (on this computer)': '말소리로 자막 만들기 (이 컴퓨터에서)', 'Spoken language': '말하는 언어', 'Detect it': '자동 감지', 'Also burn the captions into the video': '영상에 자막도 입히기', 'Chapters for the description': '설명란용 챕터', 'Thumbnail candidates': '썸네일 후보', 'Thumbnail title (optional)': '썸네일 제목 (선택)', 'Short: start time in your video (optional)': '쇼츠: 원본 영상의 시작 시각 (선택)', 'Short length (seconds)': '쇼츠 길이 (초)', 'Short framing': '쇼츠 화면', 'Crop to the middle (a person talking)': '가운데 자르기 (말하는 사람)', 'Whole picture on a blurred fill': '전체 화면 + 흐린 배경', 'A recording up to about 30 minutes works best on a laptop.': '노트북에서는 30분 정도까지의 영상이 가장 잘 돼요.', 'Silences are cut with a short breath kept on each side.': '무음은 앞뒤로 짧은 숨을 남기고 잘라요.', 'Captions and chapters': '자막과 챕터', 'Speech recognition runs on this computer (Whisper): free, nothing is uploaded.': '음성 인식은 이 컴퓨터에서 돌아가요 (Whisper): 무료이고 아무것도 업로드하지 않아요.', 'Thumbnails and Short': '썸네일과 쇼츠', 'Three frames from the start, middle and end, sharp and well lit.': '앞·중간·끝에서 선명하고 밝은 장면 3개를 골라요.', 'Cut out the silences': '무음 구간 자르기', 'Level the sound for YouTube': '유튜브 음량 맞추기', 'Captions (speech recognition on this computer)': '자막 (이 컴퓨터에서 음성 인식)', 'Short (9:16)': '쇼츠 (9:16)', 'Edited video': '편집된 영상', 'Captions (SRT: upload in YouTube Studio > Subtitles)': '자막 SRT (유튜브 스튜디오 > 자막에 업로드)', 'Edited video with captions burned in': '자막을 입힌 편집 영상', 'Chapters (paste into the description)': '챕터 (설명란에 붙여넣기)', 'Short 9:16': '쇼츠 9:16', 'No speech found.': '말소리를 찾지 못했어요.', 'Too short for chapters: YouTube needs at least three of 10 s or more.': '챕터를 만들기엔 짧아요: 유튜브는 10초 이상 챕터가 3개 이상 필요해요.', 'Speech recognition isn\'t installed on this computer. Run: pip install -r requirements-youtube.txt, then run the template again (free; the model downloads once).': '이 컴퓨터에 음성 인식이 설치돼 있지 않아요. pip install -r requirements-youtube.txt 를 실행한 뒤 템플릿을 다시 돌려 주세요 (무료, 모델은 한 번만 내려받아요).', 'Cut, level, captions, chapters, thumbnails and Short (on this computer)': '컷 편집·음량·자막·챕터·썸네일·쇼츠 (이 컴퓨터에서)', 'Not made: nothing written for them': '만들지 않음: 내용을 쓰지 않은 섹션', 'Inside view (layers)': '구조 그림 (레이어)', 'How-to steps image': '사용법 단계 이미지', 'Delete this product card?': '이 제품 카드를 지울까요?', 'Scenes to use': '쓸 장면', 'Review the keyframes: pick, remake or approve each one, then animate the approved shots.': '키프레임을 확인하세요: 샷마다 고르거나 다시 만들거나 승인한 뒤, 승인한 샷을 영상으로 만드세요.', 'accepted': '접수됨', 'Found it: the photo can fill the frame.': '찾았어요: 사진을 화면 가득 채울 수 있어요.', 'Not found: the whole photo is shown, never cropped into.': '못 찾았어요: 사진을 자르지 않고 전체를 보여줘요.', 'Cancelled': '취소됨', 'The brand you make films for: its name, logo and colours go on end cards, listings and ads.': '영상을 만들어 주는 고객 브랜드예요. 이름·로고·색이 엔딩 카드, 리스팅, 광고에 들어가요.', 'Brand name': '브랜드 이름', 'e.g. Hollow Pine Ceramics': '예: Hollow Pine Ceramics', 'The brand name, unless you write one': '비워 두면 브랜드 이름을 써요', 'Logo set (choose a file to replace)': '로고 설정됨 (바꾸려면 파일 선택)', '+ Add a language': '+ 언어 추가', 'Voiceover line': '내레이션 문구', 'Language versions (optional): adapted line per language': '언어 버전 (선택): 언어마다 다듬은 문구', 'Video of someone speaking': '말하는 사람 영상', 'Languages': '언어', 'The music has no steady beat, so the cuts stay where they were.': '음악에 일정한 비트가 없어서 컷은 그대로 뒀어요.', 'Keeps people and products consistent across images. Good default.': '여러 이미지에서 인물과 제품을 일관되게 유지해요. 기본 추천.', 'Highest detail and realism.': '디테일과 사실감이 가장 높아요.', 'Follows long, precise instructions; good at layouts.': '길고 정확한 지시를 잘 따라요. 레이아웃에 강해요.', 'Use': '사용', 'More': '더 보기', 'Image to video': '이미지→영상', 'Text to video': '프롬프트→영상', 'Sound mix': '사운드 믹스', 'Closing logo': '엔딩 로고', 'Upscaled video': '업스케일 영상', 'Sound for clip': '클립 사운드', 'Dubbed': '더빙', 'Upscaled image': '업스케일 이미지', 'Photo clean-up': '사진 보정', 'Shots': '샷', 'Look and people': '룩과 등장인물', 'Camera moves: Static, Push in, Pull back, Orbit left, Orbit right, Tilt up, Slide sideways, Handheld.': '카메라 무빙: Static(고정), Push in(다가가기), Pull back(물러나기), Orbit left/right(돌기), Tilt up(올려보기), Slide sideways(옆으로), Handheld(핸드헬드).', 'Revealed by light (7 shots, watch-ad style)': '빛으로 드러내기 (7샷, 시계 광고 스타일)', 'Detail after detail lit out of black, then the whole product; ends on your logo. Dark studio, ambient music.': '어둠 속에서 디테일이 하나씩 빛으로 드러나고 전체 제품으로 마무리, 마지막은 로고. 다크 스튜디오, 앰비언트 음악.', 'Wide in its place, medium with raking light, a macro of what makes it special, a hero shot to end on.': '공간 속 와이드 → 빛이 스치는 미디엄 → 핵심 디테일 매크로 → 히어로 샷으로 마무리.', 'Close on the closed product, the inside revealed, a hero shot.': '닫힌 제품 클로즈업 → 안을 보여주기 → 히어로 샷.', 'The room, the product in use without fiddly hand actions, a detail, a hero shot.': '공간 → 손동작 없이 쓰이는 모습 → 디테일 → 히어로 샷.', 'The film doesn\'t end on the product.': '영상이 제품으로 끝나지 않아요.', 'End with a "Hero shot:" of the product, large and centred, where the name or offer can go.': '제품을 크게 가운데 둔 "Hero shot:"으로 끝내세요. 이름이나 혜택 문구를 넣을 자리가 돼요.', 'No close-up of what makes the product special: premium films linger on material and hardware.': '제품의 핵심을 보여주는 클로즈업이 없어요. 고급 제품 영상은 소재와 금속 부품을 오래 보여줘요.', 'Add a "Macro detail:" shot of the part that sells it (the latch, the suede, the stitching).': '파는 포인트가 되는 부분(래치, 스웨이드 등)의 "Macro detail:" 샷을 넣으세요.', 'Nothing says how the light falls; flat, even light is what makes a product look cheap.': '빛이 어떻게 들어오는지 정해지지 않았어요. 평평하고 고른 빛이 제품을 싸 보이게 만들어요.', 'Use a preset\'s look, or describe one directed light ("soft window light from the side, falling into shadow").': '프리셋의 룩을 쓰거나, 방향이 있는 빛 하나를 적으세요 ("soft window light from the side, falling into shadow").', 'No shot says its size, so each is treated as a medium shot.': '샷 크기를 적은 샷이 없어서 모두 미디엄 샷으로 봐요.', 'Start each line with its size, or start from a preset.': '각 줄을 샷 크기로 시작하거나, 프리셋으로 시작하세요.', 'Change the distance or the angle of one of them (closer, lower, from the side).': '둘 중 하나의 거리나 각도를 바꾸세요 (더 가깝게, 더 낮게, 옆에서).', 'Make the still again closer, or say the size at the start of the line.': '더 가깝게 스틸을 다시 만들거나, 줄 맨 앞에 샷 크기를 적으세요.', 'Keep the same person through several shots, or none at all.': '같은 사람을 여러 샷에 걸쳐 쓰거나, 아예 빼세요.', 'Vary the distance: open wide, go closer, show a macro detail, end on a hero shot. Start each line with the size ("Wide shot:", "Close-up:", "Macro detail:", "Hero shot:").': '거리를 바꾸세요: 와이드로 열고, 가까이 가고, 매크로 디테일을 보여주고, 히어로 샷으로 끝내요. 각 줄을 샷 크기로 시작하세요 ("Wide shot:", "Close-up:", "Macro detail:", "Hero shot:").',
    'Make another still, or mark the product again if the mark is wrong.': '스틸을 다시 만들거나, 표시가 틀렸다면 제품 위치를 다시 표시하세요.',
    'Fine-tune the voice · free': '목소리 미세조정 · 무료', 'Start from': '시작 프리셋', 'Calm and close': '차분하고 가까이', 'Bright': '밝게', 'Radio': '라디오', 'Listen to 6 s · free': '6초 미리 듣기 · 무료', 'Apply to the film · free': '영상에 적용 · 무료', 'Warmth': '따뜻함', 'Edge': '선명함', 'Breath': '숨소리', 'Soft s': '치찰음 줄이기', 'Closeness': '가까움', 'Room': '잔향', 'Pitch': '높낮이', 'Music level': '음악 크기', "How it's spoken (made with the voice)": '말투 (목소리 만들 때 적용)', 'Range': '감정 폭', 'steady ↔ expressive': '차분함 ↔ 표현이 풍부함', 'Manner': '개성', 'plain ↔ more of the speaker': '담백함 ↔ 화자 개성 강하게',
    'A small nuance on this voice model; for a change you can hear, use the free tuning after (speed, pitch, warmth) or write [softly] or [whispers] into the script.': '이 음성 모델에서는 미묘한 차이만 나요. 확실히 바꾸려면 마무리 후 무료 조정(속도, 높낮이, 따뜻함)을 쓰거나, 문장에 [softly]나 [whispers]를 넣으세요.',
    'Sound effects on cuts and actions': '컷과 동작에 효과음',
    'Copy the structure of an ad you like · free': '좋아하는 광고 구조 따라 하기 · 무료', 'Reading the ad…': '광고를 읽는 중…', "Replace the shots and look you wrote with the ad's structure?": '작성한 샷과 룩을 이 광고의 구조로 바꿀까요?', 'Only the first 8 shots are used.': '앞의 8개 샷만 써요.',
    'Screen recording? The ad runs from': '화면 녹화인가요? 광고 구간:', 's (leave out the player and other screens)': '초 (플레이어·다른 화면은 빼고)', 'end': '끝', 'Seconds': '초',
    'Motion problem': '움직임 문제', 'Worth a look': '확인 필요', 'No glitches': '튐 없음', 'The check found no jumps or flicker; watch it yourself for anything physically wrong.': '검사에서 튐·깜빡임은 없었어요. 물리적으로 이상한 동작은 직접 보고 확인하세요.', 'Use this clip': '이 클립 사용', 'Picked': '선택됨', 'Frames': '프레임', 'Animating…': '영상 만드는 중…',
    'Approve stills to animate them.': '영상으로 만들 이미지를 승인하세요.', 'Make another still for this shot for about 7 credits?': '이 샷의 이미지를 하나 더 만들까요? 약 7크레딧이 들어요.',
    'Shots, one per line: what happens // camera move': '샷, 한 줄에 하나: 장면 // 카메라 무빙', 'Dance video with sound (one dancer)': '소리 있는 댄스 영상 (댄서 1명)', 'Person (full body, face clear, hands empty)': '인물 사진 (전신, 얼굴 선명, 빈손)', 'Product or person': '제품 또는 인물', 'Seconds per shot': '샷당 초', 'People in the shots': '등장인물', 'Look (optional)': '룩 (선택)',
    'Static': '고정', 'Push in': '푸시 인', 'Pull back': '풀 백', 'Orbit left': '왼쪽 오빗', 'Orbit right': '오른쪽 오빗', 'Tilt up': '틸트 업', 'Slide sideways': '옆으로 슬라이드', 'Handheld': '핸드헬드',
    'The real photo and card keep the product right in every still.': '실물 사진과 카드가 모든 이미지에서 제품을 정확하게 지켜요.',
    'Write the shots and the camera moves. Each shot starts as a still you can check, remake and approve (about 7 credits each); only approved stills are turned into motion, so expensive video is never spent on a wrong picture. Every clip gets the motion check; you pick the takes and the studio joins them.':
      '샷과 카메라 무빙을 적으세요. 샷마다 먼저 정지 이미지를 만들어 확인·재생성·승인하고(각 약 7크레딧), 승인한 이미지만 영상으로 만들어서 비싼 영상 크레딧을 잘못된 그림에 쓰지 않아요. 모든 클립에 움직임 검사를 하고, 테이크를 고르면 이어붙여 줘요.', 'Results': '성과', 'Bring back results (CSV)': '성과 가져오기 (CSV)', 'Learned': '배운 점', 'Headlines': '헤드라인', 'Pictures': '사진', 'Winner': '승자', 'Behind': '뒤처짐', 'Neck and neck': '접전', 'Too early': '아직 이름',
    'Rate': '비율', 'Impressions': '노출', 'Clicks': '클릭', 'Chance best': '최고일 확률', 'Make the next batch from these results': '이 결과로 다음 배치 만들기', 'From the last batch': '지난 배치에서',
    'Post the ads with the ad names from ads.csv (the image files carry them too). After they run, export the ad report as CSV from Meta, Google or TikTok and bring it back here to see which headline, picture and format won.':
      'ads.csv의 광고 이름(이미지 파일명과 같아요)으로 광고를 올리세요. 집행 후 메타·구글·틱톡에서 광고 보고서를 CSV로 내려받아 여기로 가져오면, 어떤 헤드라인·사진·형식이 이겼는지 보여줘요.',
    "Couldn't find the ad name and impressions columns. Export the ad-level report with Ad name, Impressions and Clicks (or Link clicks).": '광고 이름과 노출 열을 찾지 못했어요. 광고 단위 보고서를 광고 이름, 노출, 클릭(또는 링크 클릭) 열과 함께 내보내 주세요.', 'Motion check': '움직임 검사', 'Frames at a glance': '프레임 한눈에 보기', 'Mark the product on the first frame': '첫 프레임에 제품 위치 표시',
    'Check the frames with Claude · ~$0.08': 'Claude로 프레임 검사 · 약 $0.08', 'Have Claude check the frames for about $0.08?': 'Claude로 프레임을 검사할까요? 약 $0.08가 들어요.',
    '· something to look at': '· 확인할 부분 있음', '· worth a look': '· 한번 볼 만함', '· no glitches found; watch the action yourself': '· 튐·깜빡임 없음. 동작이 자연스러운지는 직접 확인하세요', 'Look': '확인',
    'Starts on your picture.': '내 사진에서 시작해요.', 'The clip doesn\'t start on your picture: the opening frame differs.': '내 사진에서 시작하지 않아요. 첫 프레임이 달라요.',
    'No sudden jumps.': '갑작스러운 튐 없음.', 'No flicker.': '깜빡임 없음.', 'The clip barely moves.': '거의 움직이지 않아요.',
    'The product keeps its look all the way through.': '처음부터 끝까지 제품 모습이 유지돼요.', 'Mark the product on the first frame to have it followed through the clip.': '첫 프레임에 제품 위치를 표시하면 클립 내내 제품을 추적해요.',
    'The clip is too short or could not be read.': '클립이 너무 짧거나 읽을 수 없어요.', 'Sign-off': '승인', 'With the maker': '작성 중', 'Art director review': 'AD 검토', 'Client review': '클라이언트 검토', 'Send to the art director': 'AD에게 보내기', 'Pass to the client': '클라이언트에게 넘기기', 'Approve for the client': '클라이언트로서 승인', 'Ask for changes': '수정 요청', 'Reopen': '다시 열기',
    'I am': '나는', 'as': '역할', 'Maker': '작성자', 'Art director': 'AD', 'Client': '클라이언트', 'Client link (no account needed)': '클라이언트 링크 (계정 필요 없음)', 'Copy': '복사', 'Copied': '복사됨',
    'Note with this step (needed when asking for changes)': '이 단계에 남길 메모 (수정 요청 시 필수)', 'Comments on the whole set': '세트 전체 코멘트', 'History': '이력',
    'Comment on this picture': '이 사진에 코멘트', 'Comment on the whole set': '세트 전체에 코멘트', 'Resolve': '해결', 'None yet.': '아직 없어요.', 'Switch “I am” to act as that person.': '그 사람으로 진행하려면 역할을 바꾸세요.', 'Say who you are.': '이름을 적어주세요.', 'Say what should change.': '무엇을 바꿔야 하는지 적어주세요.',
    'Only the maker sends it for review.': '검토 요청은 작성자만 보낼 수 있어요.', 'Only the art director passes it to the client.': '클라이언트에게는 AD만 넘길 수 있어요.', 'Only the client approves it.': '승인은 클라이언트만 할 수 있어요.',
    'There is nothing to review yet.': '아직 검토할 결과물이 없어요.', 'Review': '검토', 'Your name': '이름', 'Approve': '승인', 'Add comment': '코멘트 추가',
    'Look at each picture. Leave a comment on any picture, then approve the set or ask for changes at the bottom.': '사진을 하나씩 확인하세요. 사진마다 코멘트를 남길 수 있고, 아래에서 세트 전체를 승인하거나 수정을 요청하세요.',
    'What should change? (needed to ask for changes)': '무엇을 바꿔야 하나요? (수정 요청 시 필수)', 'Approved. Thank you.': '승인되었습니다. 감사합니다.',
    'Not waiting for your review right now.': '지금은 검토 대기 중이 아니에요.', 'Write your name first.': '먼저 이름을 적어주세요.', 'Approve this set as it is?': '이 세트를 그대로 승인할까요?',
    'This isn\'t waiting for your review right now.': '지금은 검토 대기 중이 아니에요.', 'This review link is not valid.': '유효하지 않은 검토 링크예요.', 'Ad version 9:16 · ~7 cr': '광고용 9:16 · 약 7크레딧', 'Making ad version…': '광고용 만드는 중…', 'Copy: not offered': '복사본: 제외',
    'Make a tall 9:16 ad version of this picture for about 7 credits?': '이 사진의 9:16 광고용 버전을 만들까요? 약 7크레딧이 들어요.', 'Mark product': '제품 위치 표시', 'Product marked': '제품 표시됨', 'Mark the product': '제품 위치 표시', 'Clear the mark': '표시 지우기',
    'Draw a box around the whole product.': '제품 전체를 감싸는 박스를 그려주세요.',
    'Drag a box around the whole product, open lid and hardware included. Ads can then let this photo fill the frame and keep the words off the product.':
      '열린 뚜껑과 부품까지 포함해 제품 전체를 박스로 감싸세요. 그러면 광고에서 이 사진이 화면을 꽉 채우고, 글자는 제품을 피해 들어가요.', 'Grade or test claim: only with a named standard and a test report you can show.': '등급·시험 주장: 기준 이름과 보여줄 수 있는 시험 성적서가 있을 때만 쓰세요.',
    'up to 60 ads': '최대 60개 광고',
    'Your checked scenes x several headlines x feed and story formats in one go. Every ad is checked (claims, product facts, words clear of the product, safe areas, contrast, size); only those that pass go into the set, the rest wait with the reasons. Uses pictures you already have: no credits.':
      '검수된 장면 × 여러 헤드라인 × 피드·스토리 형식을 한 번에 만들어요. 모든 광고를 검사(과장 주장, 제품 사실, 글자가 제품을 가리지 않는지, 안전 영역, 대비, 크기)해서 통과한 것만 세트에 넣고, 나머지는 이유와 함께 보류해요. 이미 있는 사진을 써서 크레딧이 들지 않아요.', 'Ad batch': '광고 대량 생산', 'Review batch': '배치 검토', 'Download passed ads (ZIP)': '통과한 광고 받기 (ZIP)',
    'Ready to post': '바로 게시 가능', 'Held back': '보류', 'Use anyway': '그래도 사용', 'Take out': '빼기', 'Why take it out? (optional)': '왜 빼나요? (선택)',
    'These failed a check. Read why before using one anyway.': '검사에서 걸린 광고예요. 그래도 쓰기 전에 이유를 읽어보세요.',
    'None passed every check.': '모든 검사를 통과한 광고가 없어요.', 'Nothing held back.': '보류된 광고가 없어요.',
    'No checked scenes yet: make a listing or an ad first.': '검수된 장면이 아직 없어요. 먼저 리스팅이나 광고를 만드세요.',
    'Scenes to use (pictures that failed a check are not offered)': '쓸 장면 (검사에 걸린 사진은 안 보여요)', 'Also the product on your brand colour': '브랜드 색 배경의 제품도 포함',
    'Headlines, one per line (up to 10, 3 to 7 words each)': '헤드라인, 한 줄에 하나 (최대 10개, 각 3~7단어)', 'Line under the headline (optional, same on every ad)': '헤드라인 아래 문구 (선택, 모든 광고 공통)',
    'Formats': '형식', 'All three': '세 가지 모두', 'Feed 1:1 + Story 9:16': '피드 1:1 + 스토리 9:16', 'Feed 1:1 only': '피드 1:1만', 'Story 9:16 only': '스토리 9:16만',
    'The card\'s facts are checked against every headline.': '카드의 사실을 모든 헤드라인과 대조해요.', 'Scenes made and checked in the studio, newest first.': '스튜디오에서 만들고 검수한 장면, 최신순.',
    'Each headline is tried on every scene and format.': '헤드라인마다 모든 장면과 형식에 적용해요.', 'Pictures made': '만든 사진', 'Usable on the first try': '첫 시도에 바로 사용',
    'Usable in the end': '최종 사용 가능', 'Tries per picture': '사진당 시도 횟수', 'Fixes per picture': '사진당 부분 수정',
    'Credits per usable picture': '쓸 수 있는 사진 1장당 크레딧', 'Commonest mistakes': '자주 나온 실수', 'Lessons since they were added': '교훈 추가 이후',
    'Studio vs a general tool': '우리 스튜디오 vs 일반 도구', 'Listing': '리스팅', 'Pictures each way': '방식별 사진 수', 'None recorded yet.': '아직 기록이 없어요.', 'No reported lessons yet.': '신고된 교훈이 아직 없어요.', 'No experiments yet.': '아직 실험이 없어요.',
    'Judge the pictures': '사진 판정', 'Make an Amazon listing first; experiments use its product photo and steps.': '먼저 아마존 리스팅을 만드세요. 실험은 그 제품 사진과 단계를 씁니다.', 'Usable': '사용 가능', 'Not usable': '사용 불가', 'Studio': '스튜디오', 'Plain': '일반', 'Making…': '만드는 중…', 'What is wrong? (optional)': '무엇이 문제인가요? (선택)',
    'How often a new picture can be used as it comes, and what a usable picture really costs. Counted from every picture made, fixed, undone, reported or checked in this studio.':
      '새 사진을 그대로 쓸 수 있는 비율과, 쓸 수 있는 사진 한 장의 실제 비용이에요. 이 스튜디오에서 만들고, 고치고, 되돌리고, 신고하고, 검수한 모든 사진을 셉니다.',
    'Make the same pictures two ways: the studio way (product card, lessons, person for the set) and the plain way (product photo and the step, as a general tool is asked). Then judge them without knowing which is which.':
      '같은 사진을 두 방식으로 만들어요: 스튜디오 방식(제품 카드, 교훈, 세트 인물)과 일반 방식(일반 도구처럼 제품 사진과 단계 설명만). 어느 쪽인지 모르는 상태로 판정합니다.',
    'Would you put this picture in the listing as it is? Compare with your product photo. Which way made each picture shows once all are judged.':
      '이 사진을 그대로 리스팅에 올리겠어요? 제품 사진과 비교하세요. 어느 방식으로 만든 사진인지는 모두 판정한 뒤에 보여줘요.', 'Compare the whole set': '세트 전체 비교', 'Compare the set': '세트 비교', 'Differs from set': '세트와 다름',
    'Differs': '다름', 'Matches': '일치', 'Changed since the last check': '마지막 점검 후 바뀜', 'Check the set': '세트 점검', 'Check again': '다시 점검',
    'Every picture side by side. They should look like one shoot: same person, watch, sleeves, table and light (a step at the car may have its own place), same product colours and hardware.':
      '모든 사진을 나란히 봅니다. 한 번에 찍은 것처럼 보여야 해요: 같은 사람, 시계, 소매, 테이블, 조명(차 장면은 장소가 달라도 됨), 같은 제품 색과 부품.',
    'Automatic set check needs Claude on this computer; compare by eye meanwhile.': '자동 세트 점검은 이 컴퓨터에 Claude 설정이 필요해요. 그동안은 눈으로 비교하세요.',
    'Pictures changed since the last check. ': '마지막 점검 후 사진이 바뀌었어요. ', 'Card': '카드', 'Edit card': '카드 편집',
    'Some steps show the product open, but the card has no photo of it open: add one so open-state hardware and the inside are drawn right.':
      '열린 상태가 나오는 단계가 있는데 카드에 열린 사진이 없어요. 열린 상태의 부품과 안쪽이 정확히 그려지도록 한 장 추가하세요.',
    'No fact about the inside (lining colour, material): pictures may invent it.': '안쪽(안감 색, 소재)에 대한 사실이 없어요. 사진이 지어낼 수 있어요.',
    'No colours in the facts: say the colour of each visible surface (outside, inside, hardware).': '사실에 색이 없어요. 보이는 면(겉, 안, 부품)마다 색을 적어 주세요.',
    'No outer size: things placed with the product may come out the wrong scale.': '외형 크기가 없어요. 같이 놓인 물건 크기가 틀릴 수 있어요.',
    'No close-up photos of real parts.': '실물 부분 클로즈업 사진이 없어요.',
    'No product card: pictures will guess at hardware, colours and inside details.': '제품 카드가 없어요. 사진이 부품, 색, 안쪽을 추측해서 그려요.',
    'Use this person for the set': '이 사람을 세트 기준으로', 'Person for the set': '세트 기준 인물',
    'A+ page preview (how it reads on Amazon; not for upload)': 'A+ 페이지 미리보기 (아마존에서 보이는 모습, 업로드용 아님)',
    'Amazon A+ content': '아마존 A+ 콘텐츠', '4 Basic modules: header, 3 features, highlights, description': '기본 모듈 4개: 헤더, 특징 3개, 하이라이트, 설명',
    "Clean A+ module images at Amazon's sizes (no text in the pictures, as Amazon asks) and a copy sheet for every text field, checked for character limits, claims Amazon rejects and facts that contradict your product card.":
      '아마존 규격의 A+ 모듈 이미지(아마존 권고대로 이미지 안에 글자 없음)와 모든 텍스트 칸의 문구표를 만들어요. 글자 수 제한, 아마존이 반려하는 표현, 제품 카드와 어긋나는 사실을 검사해요.',
    'Module 1: header': '모듈 1: 헤더', 'Module 2: three features': '모듈 2: 특징 3개', 'Module 3: highlights': '모듈 3: 하이라이트', 'Module 4: description': '모듈 4: 설명',
    "970 x 600 picture; the words go in the fields, not on the picture.": '970 x 600 이미지. 글자는 이미지가 아니라 입력 칸에 넣어요.',
    'Three 300 x 300 pictures, each with a title and text.': '300 x 300 이미지 3장, 각각 제목과 설명.',
    'One picture with a headline and up to 8 short highlights.': '이미지 1장과 헤드라인, 짧은 하이라이트 최대 8개.',
    'Plain text, no picture.': '이미지 없이 글만.', "Used for the feature and highlight pictures when you don't add photos.": '사진을 따로 넣지 않으면 특징·하이라이트 이미지에 쓰여요.',
    'Header photo (wide scene)': '헤더 사진 (가로로 넓은 장면)', 'Header headline (max 150)': '헤더 헤드라인 (최대 150자)', 'Header subheadline (max 150)': '헤더 서브헤드라인 (최대 150자)',
    'Header text (optional)': '헤더 본문 (선택)', 'Highlights headline (max 160)': '하이라이트 헤드라인 (최대 160자)', 'Highlights text (max 1000)': '하이라이트 본문 (최대 1000자)',
    'Highlights, one per line (up to 8, max 100 each)': '하이라이트, 한 줄에 하나 (최대 8개, 각 100자)', 'Product description text (max 6000)': '제품 설명 (최대 6000자)',
    'Highlights photo (optional: the product)': '하이라이트 사진 (선택: 없으면 제품)', 'Module images (no text in them) and the copy sheet': '모듈 이미지(글자 없음)와 문구표',
    'A+ copy sheet (paste into A+ Content Manager)': 'A+ 문구표 (A+ Content Manager에 붙여넣기)',
    'Ad set review': '광고 세트 검토', 'Review ads': '광고 검토', 'Remake reel · free': '릴스 다시 만들기 · 무료', 'Making reel…': '릴스 만드는 중…',
    'Headline': '헤드라인', 'Line under the headline': '헤드라인 아래 한 줄', 'Offer badge': '혜택 배지',
    'Update this version · free': '이 버전 업데이트 · 무료', 'Make version B · free': 'B 버전 만들기 · 무료', 'Updating…': '업데이트 중…',
    'Remove version B': 'B 버전 삭제', 'Version A': 'A 버전', 'Version B': 'B 버전', 'Background': '배경',
    'Version B uses the same picture with other words, for an A/B test. Change the headline, then make it.':
      'B 버전은 같은 사진에 다른 문구를 써서 A/B 테스트용으로 만들어요. 헤드라인을 바꾼 뒤 만드세요.',
    'Use another photo': '다른 사진 쓰기', 'Upload a scene': '장면 사진 올리기', 'Product only': '제품만',
    'All checks passed.': '모든 검사 통과.', 'Write a headline first.': '먼저 헤드라인을 적어 주세요.',
    'Find the product in the scene (Claude, about $0.02)': '장면에서 제품 위치 찾기 (Claude, 약 $0.02)',
    'The painted part is the product (use its product card)': '칠한 부분이 제품이에요 (제품 카드 사용)',
    'Social ad set': '소셜 광고 세트', '3 images (1:1, 4:5, 9:16) + optional 9:16 reel': '이미지 3장 (1:1, 4:5, 9:16) + 선택: 9:16 릴스',
    'One product photo becomes a feed square, a feed portrait and a story ad in your brand fonts, with a call to action, safe areas for Stories, and claim, contrast and size checks. Optional short reel.':
      '제품 사진 한 장으로 피드 정사각형, 피드 세로형, 스토리 광고를 브랜드 폰트로 만들어요. 행동 유도 버튼, 스토리 안전 영역, 광고 문구·대비·글자 크기 검사가 들어가요. 짧은 릴스도 선택할 수 있어요.',
    'Headline (short: 3 to 7 words)': '헤드라인 (짧게: 3~7단어)', 'Line under the headline (optional)': '헤드라인 아래 한 줄 (선택)',
    'Button': '버튼', 'Offer badge (optional)': '혜택 배지 (선택)',
    'Scene photo (optional; otherwise generated, or the product on your brand colour)': '장면 사진 (선택: 없으면 생성하거나 브랜드 색 배경에 제품)',
    'Scene to generate (optional)': '생성할 장면 (선택)', 'Generate the scene when there is no scene photo (about 7 credits)': '장면 사진이 없으면 장면 생성 (약 7크레딧)',
    'People in the scene': '장면 속 인물', 'Look for the generated scene (optional)': '생성 장면의 분위기 (선택)',
    'Also make a short 9:16 reel (local, free)': '9:16 짧은 릴스도 만들기 (로컬, 무료)', 'Add a music bed to the reel (about 6 credits)': '릴스에 배경음악 넣기 (약 6크레딧)',
    'Words': '문구', 'Picture': '사진', 'Reel': '릴스',
    'Short reads best: the headline is read in about a second.': '짧을수록 잘 읽혀요: 헤드라인은 1초 안에 읽혀요.',
    'Your own scene photo, a generated one, or the product on your brand colour.': '직접 찍은 장면, 생성한 장면, 또는 브랜드 색 배경에 제품.',
    'The story ad as a short vertical video ending on your logo.': '스토리 광고를 로고로 끝나는 짧은 세로 영상으로.',
    'The real photo is the reference for everything generated.': '실제 사진이 모든 생성의 기준이 돼요.',
    'Feed square 1:1': '피드 정사각형 1:1', 'Feed portrait 4:5': '피드 세로형 4:5', 'Story / Reels 9:16': '스토리·릴스 9:16', '9:16 reel': '9:16 릴스',
    'Scene with the product as reference': '제품을 참조로 한 장면', 'Shop now': '지금 구매', 'Learn more': '자세히 보기',
    'Quality checks': '품질 검사', 'Lessons…': '교훈 목록…', 'Lessons': '교훈 목록', 'Reported': '신고된 것', 'Built in': '기본 내장',
    'Every new picture is checked against known mistakes (the lessons) and the product card before it replaces one in use.':
      '새 사진은 쓰던 사진을 바꾸기 전에 알려진 실수(교훈)와 제품 카드 기준으로 검사를 받아요.',
    'Check every new picture automatically with Claude (about $0.08 each)': '새 사진마다 Claude로 자동 검사 (장당 약 $0.08)',
    'Needs Claude on this computer: run "ant auth login" (or set ANTHROPIC_API_KEY) and restart the studio. Until then, the checks show as a checklist when you pick a picture.':
      '이 컴퓨터에 Claude 연결이 필요해요: "ant auth login"을 실행하거나 ANTHROPIC_API_KEY를 설정한 뒤 스튜디오를 다시 켜세요. 그 전까지는 사진을 고를 때 체크리스트로 보여줘요.',
    'Report a problem': '문제 신고', 'Checked': '검사 통과', 'Failed check': '검사 실패', 'Checking…': '검사 중…',
    'The picture is marked as failed and the problem becomes a lesson: new pictures are told to avoid it and are checked for it.':
      '이 사진은 실패로 표시되고, 문제는 교훈으로 저장돼요. 앞으로 새 사진은 이걸 피하도록 지시받고 검사도 받아요.',
    'What is wrong?': '무엇이 잘못됐나요?', 'How it should look instead (optional)': '대신 어떻게 보여야 하나요 (선택)',
    'This product only': '이 제품만', 'Every product': '모든 제품', 'Save the lesson · free': '교훈 저장 · 무료',
    'Save and fix this part…': '저장하고 이 부분 고치기…', 'Say what is wrong.': '무엇이 잘못됐는지 적어 주세요.',
    'Mistakes the studio has learned to avoid. Each one adds a line to generation prompts (when it has one) and a check every new picture must pass.':
      '스튜디오가 피하도록 배운 실수들이에요. 각각 생성 프롬프트에 한 줄(있는 경우)을 더하고, 새 사진이 통과해야 할 검사 항목이 돼요.',
    'None yet. Use "Report a problem" on a picture.': '아직 없어요. 사진에서 "문제 신고"를 쓰세요.',
    'One product': '한 제품', 'Check before you pick': '고르기 전에 확인하세요',
    'e.g. the handle sticks out further than the real one': '예: 손잡이가 실제보다 더 튀어나와 있어요',
    'e.g. the handle joins the body in two places, flush with the glaze': '예: 손잡이는 몸통에 두 군데로 붙고, 유약 면과 매끈하게 이어져요',
    'Pick a picture': '사진 고르기', 'Pick the scene': '장면 고르기', 'In use now': '지금 사용 중', 'In use': '사용 중',
    'Use this · free': '이걸로 쓰기 · 무료', 'Using…': '바꾸는 중…', 'Compare with the real parts on the right. The picture you replace can come back with Undo; the others stay here to pick later.':
      '오른쪽 실물 사진과 비교해 고르세요. 바뀌는 사진은 되돌리기로 돌아올 수 있고, 나머지는 여기 남아 나중에 고를 수 있어요.',
    'None of the new pictures came through.': '새 사진이 하나도 나오지 않았어요.',
    'Product cards': '제품 카드', 'Product cards…': '제품 카드…', 'Edit cards…': '카드 편집…', 'Products': '제품',
    'Product card (real parts, facts, what never to show)': '제품 카드 (실물 부분, 확정 사실, 금지 사항)',
    'What each real product looks like: close-ups of its parts, facts that must stay true, and what pictures must never show.':
      '실제 제품의 모습: 부분 클로즈업, 꼭 지켜야 할 사실, 사진에 절대 나오면 안 되는 것.',
    'Tell the studio once what the real product looks like. Generated scenes and fixes get the close-ups as references and the facts in the prompt, and the wording check flags copy that contradicts a fact.':
      '실제 제품이 어떻게 생겼는지 한 번만 알려주세요. 장면 생성과 부분 수정에 클로즈업이 참조로, 사실이 프롬프트로 들어가고, 문구 검사가 사실과 어긋나는 표현을 잡아내요.',
    'Product name': '제품 이름', 'Outer size': '외형 크기',
    'Facts that must stay true, one per line': '꼭 지켜야 할 사실 (한 줄에 하나)',
    'Never show, one per line': '절대 나오면 안 되는 것 (한 줄에 하나)',
    'Close-ups of real parts': '실물 부분 클로즈업', '(up to 6; the first 3 go with each picture)': '(최대 6장, 앞의 3장이 사진마다 함께 들어가요)',
    'Add a close-up': '클로즈업 추가', 'e.g. the handle, side view': '예: 옆에서 본 손잡이',
    'Which part, e.g. handle, side view': '어느 부분인지, 예: 손잡이(옆에서)', 'Remove': '삭제',
    'Save card': '카드 저장', 'New card': '새 카드', 'Delete this card': '이 카드 삭제', 'Saved': '저장됨',
    'No cards yet.': '아직 카드가 없어요.',
    'Give the product a name.': '제품 이름을 적어 주세요.', 'Say which part each close-up shows.': '클로즈업마다 어느 부분인지 적어 주세요.',
    'Up to 6 close-ups per card.': '카드마다 클로즈업은 최대 6장이에요.', 'Undo · free': '되돌리기 · 무료', 'Fix part of the picture': '사진 일부 수정',
    "Paint over only the part to change. Everything you don't paint is put back exactly as it was.":
      '바꿀 부분만 칠하세요. 칠하지 않은 곳은 원본 그대로 되돌려 놓아요.',
    'Brush': '브러시', 'Eraser': '지우개', 'Check cost': '비용 확인', 'Cancel': '취소',
    'What should change in the painted part?': '칠한 부분을 어떻게 바꿀까요?',
    'e.g. make the handle meet the body cleanly, as in the photo': '예: 사진처럼 손잡이가 몸통에 깔끔하게 붙게',
    'Photo of the real part (optional)': '실물 부분 사진 (선택)',
    'A close-up of the real part (a latch, a logo, a stitch) helps the AI copy its exact shape.':
      '래치·로고·스티치 같은 실물 클로즈업을 올리면 AI가 실제 모양을 그대로 따라 그려요.',
    'The AI will copy the real part from this photo.': 'AI가 이 사진의 실물 모양을 따라 그려요.',
    'Paint over the part to change first.': '먼저 바꿀 부분을 칠하세요.',
    'Say what should change in the painted part.': '칠한 부분을 어떻게 바꿀지 적어 주세요.',
    'Paint the part to change': '바꿀 부분 칠하기',
    'Scene': '장면',
    'Step 1': '1단계',
    'Step 2': '2단계',
    'Step 3': '3단계',
    'none': '없음',
    'Move up': '위로',
    'Move down': '아래로',
    'No problems found in the wording.': '문구에서 문제를 찾지 못했어요.',
    'The main image is your photo on pure white; change the photo to change it.': '메인 이미지는 제품 사진을 순백 배경에 올린 거예요. 바꾸려면 사진을 바꾸세요.',
    'Main image': '메인 이미지',
    'Benefits': '혜택',
    'How to use': '사용법',
    'Size': '사이즈',
    'Phone size': '폰 크기로 보기', 'Full size': '원래 크기로 보기',
    'Inside view': '구조 그림', 'A drawn cross-section of the materials, outside first (a shielding layer also shows the signal stopping).': '소재 단면을 바깥층부터 그림으로 보여줘요 (차폐층이 있으면 신호가 막히는 모습도 그려요).',
    'Layers, outside first, one per line (Name: what it does)': '층, 바깥부터 한 줄에 하나씩 (이름: 설명)', 'Inside view headline': '구조 그림 헤드라인', 'Inside view footer line (optional)': '구조 그림 아래 문구 (선택)',
    'Use the brand look': '브랜드 룩 적용', 'Look and people in generated scenes': '생성 장면의 룩과 인물', 'Scene look': '장면 룩',
    'Added to scenes in templates, and in the Images and Video tabs when "Use the brand look" is on.': '템플릿의 장면에 들어가고, 이미지·영상 탭에서는 "브랜드 룩 적용"을 켜면 들어가요.',
    'Whole set': '세트 전체', 'Your product photo': '제품 사진', 'Generated picture': '생성된 사진', 'Generated scene': '생성된 장면', 'Compare with your product photo': '제품 사진과 비교',
    'Make video': '영상 만들기', 'Making video…': '영상 만드는 중…', 'Remake video': '영상 다시 만들기',
    "Product photo for the video's last frame (optional; plain background, e.g. with a key inside)": '영상 마지막 컷 제품 사진 (선택; 단색 배경, 예: 키가 들어 있는 모습)',
    'Done': '완료', 'Running': '진행 중', 'Failed': '실패', 'OK': '통과', 'Check': '확인', 'Fix': '수정', 'Note': '참고', 'view': '보기', 'Template runs': '템플릿 실행 기록',
    // dance
    'New dance video': '새 댄스 영상',
    'A photo of a person plus a reference dance video. The person performs the reference moves, with the song.':
      '인물 사진과 레퍼런스 댄스 영상을 넣으면, 사진 속 인물이 노래에 맞춰 그 춤을 춰요.',
    'Person': '인물', 'Add a photo': '사진 추가', 'Camera original, full body, face clear, hands empty': '원본 사진, 전신, 얼굴이 잘 보이고 손은 비어 있게',
    'Clean up the photo': '사진 정리', '(about $0.11)': '(약 $0.11)', 'Clean up': '정리하기',
    'e.g. remove the laundry rack and toys, empty hands': '예: 빨래 건조대와 장난감 지우기, 손에 든 것 지우기',
    'Reference dance': '레퍼런스 댄스', 'Add a dance video': '댄스 영상 추가',
    "One dancer, front-on, full body. Screen recordings are fine: the phone's buttons are cropped off.":
      '한 명이 정면에서 전신으로 추는 영상. 화면 녹화도 괜찮아요. 폰 버튼은 잘라내요.',
    'Start': '시작', 'End': '끝', 'Start here': '여기서 시작', 'End here': '여기서 끝', 'Reset crop': '크롭 초기화',
    'Crop (the pink box is what the model sees)': '크롭 (분홍 상자가 모델이 보는 영역)',
    'Left': '왼쪽', 'Top': '위', 'Width': '너비', 'Height': '높이',
    'Generate': '생성', 'Model': '모델', 'Auto': '자동', 'Project code': '프로젝트 코드', 'Optional': '선택',
    'Copy full-body movement': '전신 움직임 따라하기', 'Expression intensity': '표정 강도',
    'Test 3 s first (a cheap check that the vendor accepts this reference)': '3초 테스트 먼저 (업체가 이 레퍼런스를 받아주는지 싸게 확인)',
    'Add a photo and a dance video to see the cost.': '사진과 댄스 영상을 넣으면 비용이 보여요.',
    'Offline demo (no key)': '오프라인 데모 (키 없음)', 'Offline demo.': '오프라인 데모.',
    'Demo only: a stand-in made on this computer, no credits.': '데모 전용: 이 컴퓨터에서 만든 대체물이에요. 크레딧은 안 들어요.',
    // images
    'New images': '새 이미지',
    'Explore an idea four images at a time, keep products and people consistent with references, then vary, upscale or animate the best.':
      '아이디어를 4장씩 탐색하고, 레퍼런스로 제품과 인물을 일관되게 유지한 다음, 좋은 것을 변형·업스케일·영상으로 만들어요.',
    'Describe the image': '이미지 설명', 'Packshot': '제품 컷', 'Poster with headline': '헤드라인 포스터', 'Lifestyle': '라이프스타일',
    'Portrait': '인물', 'Flat lay': '플랫레이', 'Moodboard tile': '무드보드 타일',
    'References': '레퍼런스', '(optional)': '(선택)',
    'Up to 4. Mark people as "Person" so their face stays the same.': '최대 4장. 사람은 "인물"로 표시해야 얼굴이 유지돼요.',
    'Add reference images': '레퍼런스 이미지 추가',
    'Shape': '비율', 'Vertical 9:16': '세로 9:16', 'Portrait 3:4': '세로 3:4', 'Square 1:1': '정사각 1:1', 'Landscape 4:3': '가로 4:3',
    'Wide 16:9': '와이드 16:9', 'Landscape 16:9': '가로 16:9', 'Quality': '품질', 'Moodboard': '무드보드', 'None': '없음', 'Manage boards': '보드 관리',
    'Generate images': '이미지 생성',
    // audio
    'Voiceovers in 49 voices, music and sound effects. Mix them onto any clip from the Sound button in the monitor.':
      '49가지 목소리의 내레이션, 음악, 효과음을 만들어요. 모니터의 사운드 버튼으로 어떤 클립에든 섞을 수 있어요.',
    'Voiceover': '내레이션', 'Music': '음악', 'Sound effect': '효과음', 'Script': '대본', 'Voice': '목소리', 'Speed': '속도', 'Language': '언어',
    'English': '영어', 'Korean': '한국어', 'French': '프랑스어', 'German': '독일어', 'Spanish': '스페인어', 'Italian': '이탈리아어', 'Dutch': '네덜란드어',
    'Portuguese': '포르투갈어', 'Polish': '폴란드어', 'Swedish': '스웨덴어', 'Japanese': '일본어', 'Chinese': '중국어', 'Danish': '덴마크어',
    'Finnish': '핀란드어', 'Czech': '체코어', 'Slovak': '슬로바키아어', 'Romanian': '루마니아어', 'Bulgarian': '불가리아어', 'Croatian': '크로아티아어',
    'Greek': '그리스어', 'Ukrainian': '우크라이나어', 'Russian': '러시아어', 'Turkish': '터키어', 'Arabic': '아랍어', 'Hindi': '힌디어', 'Tamil': '타밀어',
    'Indonesian': '인도네시아어', 'Malay': '말레이어', 'Filipino': '필리핀어',
    'Expressive model: add tags like [whispers], [laughs] or [pause] in the script.': '표현력 모델: 대본에 [whispers], [laughs], [pause] 같은 태그를 넣을 수 있어요.',
    'Describe the track': '음악 설명', 'Uplifting brand': '밝은 브랜드', 'Luxury': '럭셔리', 'Tech product': '테크 제품', 'Lo-fi social': '로파이 소셜', 'Epic reveal': '웅장한 공개',
    'Describe genre, mood, instruments and tempo. Artist or song names are rejected by the model.': '장르, 분위기, 악기, 템포를 적어주세요. 가수나 곡 이름은 모델이 거부해요.',
    'Length': '길이', 'Instrumental (no vocals)': '연주곡 (보컬 없음)', 'Describe the sound': '소리 설명', 'Seamless loop': '끊김 없는 루프',
    'Versions': '버전 수', 'Generate audio': '오디오 생성',
    // video
    'New video from a prompt': '프롬프트로 새 영상', 'Describe a shot, optionally with a still as the first frame.': '샷을 설명하세요. 원하면 첫 프레임으로 쓸 이미지를 넣을 수 있어요.',
    'Describe the shot': '샷 설명', 'Product hero': '제품 히어로', 'Beauty': '뷰티', 'Food': '푸드', 'Fashion': '패션', 'Automotive': '자동차',
    'Lifestyle social': '라이프스타일 소셜', 'Architecture': '건축', 'Shot presets': '샷 프리셋',
    'Subject': '피사체', 'Action': '동작', 'Setting': '장소', 'Camera': '카메라', 'Light': '조명', 'Lens / look': '렌즈 / 룩', 'Style': '스타일',
    'Static, locked-off': '고정 샷', 'Slow push-in': '천천히 다가가기', 'Slow pull-out': '천천히 물러나기', 'Orbit around the subject': '피사체 주위 회전',
    'Dolly left to right': '왼쪽에서 오른쪽 달리', 'Crane up, rising reveal': '크레인 업, 위로 올라가며 공개', 'Handheld, natural sway': '핸드헬드, 자연스러운 흔들림',
    'Top-down overhead': '위에서 내려다보기', 'Low angle, looking up': '로우 앵글, 올려다보기', 'Tracking alongside': '나란히 따라가기',
    'Soft studio light': '부드러운 스튜디오 조명', 'Rim light, dark background': '림 라이트, 어두운 배경', 'Golden hour sun': '골든아워 햇빛',
    'Overcast daylight': '흐린 날 자연광', 'Neon night, coloured reflections': '네온 야경, 색 반사', 'High-key, bright and clean': '하이키, 밝고 깨끗하게',
    'Low-key, dramatic shadows': '로우키, 극적인 그림자', 'Window light, soft and warm': '창가 빛, 부드럽고 따뜻하게',
    '35mm, natural perspective': '35mm, 자연스러운 원근', '24mm wide': '24mm 광각', '85mm portrait, creamy background': '85mm 인물, 부드러운 배경 흐림',
    '100mm macro, extreme detail': '100mm 매크로, 극세밀', 'Anamorphic, cinematic flares': '아나모픽, 시네마틱 플레어',
    'Premium commercial, clean': '프리미엄 광고, 깔끔하게', 'Cinematic, 35mm film grain': '시네마틱, 35mm 필름 그레인', 'Editorial fashion': '에디토리얼 패션',
    'Documentary, authentic': '다큐멘터리, 자연스럽게', 'Pastel and airy': '파스텔, 가볍게', 'Moody and dark': '무디하고 어둡게', 'Vibrant social, punchy colour': '선명한 소셜, 강한 색감',
    'Prompt sent to the model (edit freely)': '모델에 보내는 프롬프트 (자유롭게 수정)',
    'Write what the camera sees: subject, action, setting, light, camera move.': '카메라에 보이는 것을 적으세요: 피사체, 동작, 장소, 조명, 카메라 움직임.',
    'First frame': '첫 프레임', 'Add a still to animate': '움직일 이미지 추가', 'Without one, the video is made from the prompt alone.': '없으면 프롬프트만으로 영상을 만들어요.',
    'Remove the still': '이미지 빼기', 'Frame': '화면 비율', 'Takes': '테이크 수', 'Generate sound (Veo doubles the price)': '소리도 생성 (Veo는 가격 2배)',
    // edit
    'Change an existing clip with a written instruction: time of day, objects, clothes, style.': '글로 지시해서 기존 클립을 바꿔요: 시간대, 사물, 옷, 스타일.',
    'Video to edit': '편집할 영상', 'Add a video': '영상 추가', '2 to 30 seconds is edited. The sound is kept and put back.': '2~30초 구간을 편집해요. 원래 소리는 그대로 다시 붙여요.',
    'What should change': '바꿀 내용', 'Make it night with warm street lights': '따뜻한 가로등이 켜진 밤으로', 'Change the season to snowy winter': '눈 내린 겨울로',
    'Remove the logo': '로고 지우기', 'Make it look like 35mm film': '35mm 필름 느낌으로', 'Change the jacket to red': '재킷을 빨간색으로',
    'Edit': '편집', 'Add a video to see the cost.': '영상을 넣으면 비용이 보여요.', 'Edit video': '영상 편집하기',
    // monitor
    'Monitor': '모니터', 'Reference': '레퍼런스', 'Reference (what the model saw)': '레퍼런스 (모델이 본 화면)', 'Result appears here': '결과가 여기 나와요', 'Result': '결과',
    'Review status': '검수 상태', 'Draft': '초안', 'In review': '검수 중', 'Approved': '승인', 'Rejected': '반려', 'Star': '별표',
    'Note for the team (saved automatically)': '팀 메모 (자동 저장)',
    'Continue this shot': '이 샷 이어 만들기', 'Sound': '사운드', 'Upscale': '업스케일', 'Deliver': '납품', 'Add to edit': '편집에 추가', 'Add to board': '보드에 추가',
    'Download': '다운로드', 'Vary (4 more like this)': '변형 (비슷한 것 4장 더)', 'Upscale 2×': '2배 업스케일', 'Animate': '영상으로 만들기', 'Use as reference': '레퍼런스로 쓰기',
    'Board': '보드', 'Role': '역할', 'Create a board first': '먼저 보드를 만드세요', 'Product': '제품', 'Location': '장소', 'Add': '추가',
    "Starts the next shot from this clip's last frame, so the scene carries on.": '이 클립의 마지막 프레임에서 다음 샷을 시작해서 장면이 이어져요.',
    'What happens next, e.g. the camera rises to reveal the city skyline': '다음에 일어날 일, 예: 카메라가 올라가며 도시 스카이라인이 드러남',
    '1 take': '1 테이크', '2 takes': '2 테이크', 'Make next shot': '다음 샷 만들기',
    'Mix voice, music and effects': '목소리, 음악, 효과음 믹스', '+ Voiceover': '+ 내레이션', '+ Music': '+ 음악', '+ Sound effect': '+ 효과음', 'Upload audio': '오디오 올리기',
    "Clip's own sound": '클립 원래 소리', 'Lower music under the voice': '목소리 나올 때 음악 줄이기', 'Mix': '믹스',
    'Make voiceovers and music in the Audio tab; they appear here to pick from.': '오디오 탭에서 내레이션과 음악을 만들면 여기서 고를 수 있어요.',
    'Make one in the Audio tab': '오디오 탭에서 만드세요',
    'Sound effects that match the picture': '화면에 맞는 효과음', 'Optional hint, e.g. rain on glass, distant traffic': '선택 힌트, 예: 유리창의 빗소리, 먼 차 소리',
    'Keep dialogue': '대사 유지', 'Language versions (for ads)': '언어 버전 (광고용)', 'Script in the new language': '새 언어 대본', 'Make language version': '언어 버전 만들기',
    'Dub into another language': '다른 언어로 더빙',
    'Best for people speaking on camera. For voiceover spots, use language versions above (it keeps the music clean and the pace natural).':
      '카메라 앞에서 말하는 영상에 좋아요. 내레이션 광고는 위의 언어 버전을 쓰세요 (음악이 깨끗하고 속도가 자연스러워요).',
    "Keep the speaker's voice": '화자 목소리 유지', 'Dub': '더빙',
    'Upscale for delivery': '납품용 업스케일', 'Natural': '자연스럽게', 'Vivid': '선명하게', 'Creativity': '창의성', 'Smoother motion too': '움직임도 부드럽게',
    'Low creativity keeps faces and products exactly as they are; higher adds invented detail.': '창의성이 낮으면 얼굴과 제품을 그대로 유지하고, 높으면 없던 디테일을 더해요.',
    'Smooth motion': '부드러운 움직임', 'Convert frame rate': '프레임레이트 변환',
    'Platform versions with your brand end card and an AI label. A provenance file comes with them.': '브랜드 엔드카드와 AI 표시를 넣은 플랫폼별 버전이에요. 출처 기록 파일이 함께 나와요.',
    'Fit (blurred fill)': '맞추기 (흐린 배경 채움)', 'Crop to fill': '잘라서 채우기', '"AI-generated" label': '"AI 생성" 표시', 'Brand end card': '브랜드 엔드카드', 'Make versions': '버전 만들기',
    // library
    'Library': '라이브러리', 'Usage CSV': '사용 내역 CSV', 'All projects': '모든 프로젝트', 'Any status': '모든 상태', 'All types': '모든 종류',
    'Dance': '댄스', 'Text / image to video': '텍스트·이미지 → 영상', 'Video edit': '영상 편집', 'Edits': '편집본', 'Photo clean-ups': '사진 정리',
    'Starred only': '별표만', 'Nothing here yet.': '아직 아무것도 없어요.', 'Project': '프로젝트', 'Type': '종류', 'Format': '포맷',
    'Crossfade': '크로스페이드', 'Cut': '컷', 'Build edit': '편집본 만들기', 'Clear': '비우기',
    // spend
    'Spend': '지출', 'From this studio’s usage log': '이 스튜디오의 사용 기록 기준', 'Spent': '사용액', 'Jobs': '작업', 'Lost on rejected jobs': '거절된 작업 손실',
    'charged with no output': '결과 없이 과금됨', 'By model': '모델별', 'Nothing yet.': '아직 없어요.', 'By project': '프로젝트별', 'By month': '월별',
    // boards + kit
    'Moodboards': '무드보드', 'Create': '만들기', 'New board name': '새 보드 이름', 'Name': '이름', 'Look notes': '룩 노트', 'Picks this board automatically': '이 보드를 자동으로 골라요',
    'e.g. muted earth tones, soft window light, 35mm film grain, lots of negative space': '예: 차분한 어스톤, 부드러운 창가 빛, 35mm 필름 그레인, 넉넉한 여백',
    'Images: people and products keep their identity; style and location set the mood. Image models use as many as they accept, people and products first.':
      '이미지: 인물과 제품은 모습을 유지하고, 스타일과 장소는 분위기를 정해요. 이미지 모델은 받을 수 있는 만큼 쓰고, 인물과 제품을 먼저 써요.',
    'Add images': '이미지 추가', 'Save': '저장', 'Delete board': '보드 삭제', 'Close': '닫기',
    'Used for the studio\'s look, end cards and AI labels on delivered files.': '스튜디오 화면, 엔드카드, 납품 파일의 AI 표시에 쓰여요.',
    'End card line': '엔드카드 문구', 'AI label text': 'AI 표시 문구', 'Main colour': '메인 색', 'Accent': '강조 색',
    'Logo (PNG with transparency)': '로고 (투명 배경 PNG)', 'Shown on end cards': '엔드카드에 표시돼요',
    // ad layout editor
    "Arrange the ad": "광고 배치 편집",
    "Arrange": "배치 편집",
    "Move": "옮기기",
    "Photo": "사진",
    "Drag the words on the ad. The dotted lines are where a story's own bars cover it.": "광고 위에서 문구를 끌어 옮기세요. 점선 바깥은 스토리 앱의 상단·하단 바가 가리는 곳이에요.",
    "Drag the photo to frame it; the slider zooms. The product's outline shows where it lands.": "사진을 끌어 구도를 잡고, 슬라이더로 확대하세요. 점선 상자가 제품 위치예요.",
    "Photo zoom": "사진 확대",
    "Headline size": "헤드라인 크기",
    "Align": "정렬",
    "Centre": "가운데",
    "Automatic": "자동",
    "Light text": "밝은 글자",
    "Dark text": "어두운 글자",
    "Save this size · free": "이 사이즈 저장 · 무료",
    "Save on all three sizes · free": "세 사이즈 모두에 저장 · 무료",
    "Back to the automatic layout": "자동 배치로 되돌리기",
    "The words sit on the product: move them, or frame the photo so the product is elsewhere.": "문구가 제품 위에 있어요: 문구를 옮기거나, 제품이 다른 곳에 오도록 사진 구도를 바꾸세요.",
    "The words stay clear of the product.": "문구가 제품을 가리지 않아요.",
    "Layout: arranged by hand.": "배치: 직접 편집함.",
    "Text and button sit inside the story safe area (top 14%, bottom 20% kept clear).": "문구와 버튼이 스토리 안전 영역 안에 있어요 (위 14%, 아래 20% 비움).",
    "Text reaches into the top 14% or bottom 20%, where the app's own bars cover it. Shorten the headline.": "문구가 위 14%나 아래 20%에 걸쳐요. 앱의 바가 가리는 곳이에요. 헤드라인을 줄이세요.",
    "Text reaches into the top 14% or bottom 20%, where the app's own bars cover it. Move the words between the dotted lines.": "문구가 위 14%나 아래 20%에 걸쳐요. 앱의 바가 가리는 곳이에요. 점선 사이로 옮기세요.",
    "The words may sit on the product. Use a scene where the product is higher in the frame, or a calmer lower third.": "문구가 제품 위에 올 수 있어요. 제품이 화면 위쪽에 있는 장면이나, 아래쪽이 차분한 장면을 쓰세요.",
    "The words may sit on the product. Shorten the words.": "문구가 제품 위에 올 수 있어요. 문구를 줄이세요.",
    "Layout: photo fills the frame, words below the product.": "배치: 사진이 화면을 채우고 문구는 제품 아래.",
    "Layout: photo on the left, words on the right.": "배치: 사진 왼쪽, 문구 오른쪽.",
    "Layout: the whole photo above the words (no crop into the product).": "배치: 문구 위에 사진 전체 (제품을 자르지 않음).",
    "Layout: the product on your brand colour.": "배치: 브랜드 색 위에 제품.",
    // canvas
    "My first canvas": "첫 캔버스",
    "Canvas": "캔버스",
    "Put pictures, words and generations on a board and join them with lines. Branch from any result; every card keeps what it made.": "사진, 문구, 생성 카드를 보드에 놓고 선으로 이으세요. 어떤 결과에서든 갈래를 나눌 수 있고, 카드마다 만든 결과가 남아요.",
    "New canvas": "새 캔버스",
    "Generate image": "이미지 생성",
    "Generate video": "영상 생성",
    "Fit to screen": "화면에 맞추기",
    "Delete canvas": "캔버스 삭제",
    "Canvas name": "캔버스 이름",
    "Saving…": "저장 중…",
    "Words to join into a generation: a subject, a look, a line of copy": "생성 카드로 이어질 문구: 대상, 분위기, 카피 한 줄",
    "A product, a person, a style reference": "제품, 인물, 스타일 레퍼런스",
    "What to make (joined text comes first)": "만들 것 (이어진 문구가 앞에 붙어요)",
    "1 image": "이미지 1장",
    "The shot: what moves, how the camera moves": "샷 설명: 무엇이 움직이고 카메라는 어떻게 움직이는지",
    "In": "입력",
    "Drag to another card": "다른 카드로 끌어서 잇기",
    "Pass this one along the lines": "이 결과를 선으로 넘기기",
    "Click to remove this line": "클릭하면 이 선이 지워져요",
    "Name of the new canvas": "새 캔버스 이름",
    "Untitled canvas": "제목 없는 캔버스",
    "Delete this canvas? The pictures and clips it made stay in the library.": "이 캔버스를 지울까요? 만든 사진과 클립은 라이브러리에 남아요.",
    "These two cards can't be joined that way: lines go into a generation card.": "이 두 카드는 그렇게 이을 수 없어요: 선은 생성 카드로 들어가야 해요.",
    "A video starts from one picture: join only one.": "영상은 사진 한 장에서 시작해요: 하나만 이으세요.",
    "Remove this card? What it made stays in the library.": "이 카드를 지울까요? 만든 결과는 라이브러리에 남아요.",
    "This model's price isn't published, so the cost is unknown until it runs. Start anyway?": "이 모델은 가격이 공개되지 않아서 실행 전에는 비용을 알 수 없어요. 그래도 시작할까요?",
    "Write what to make, on the card or in a joined text card.": "만들 것을 카드나 이어진 문구 카드에 적어 주세요.",
    "Only a generation card can run.": "생성 카드만 실행할 수 있어요.",
    "This canvas was changed in another window. Reload it to see the latest.": "다른 창에서 이 캔버스가 바뀌었어요. 새로고침해서 최신 상태를 보세요.",
    "Add a card from the bar above. Join cards by dragging from a card's right dot to another card. Drag the empty space to move around; scroll to zoom. Shift-click card titles to select several; Delete removes them.": "위 막대에서 카드를 추가하세요. 카드 오른쪽 점을 다른 카드로 끌면 이어져요. 빈 곳을 끌면 이동, 스크롤하면 확대·축소돼요. Shift를 누른 채 카드 제목을 클릭하면 여러 개를 고르고, Delete로 지워요.",
    "Edit image": "이미지 수정",
    "Add sound": "소리 입히기",
    "Mix · free": "믹스 · 무료",
    "Pick from the library": "라이브러리에서 고르기",
    "What to change in the joined picture. More joined pictures are copied from.": "이어진 사진에서 바꿀 것. 더 이어진 사진은 참고용으로 따라 그려요.",
    "2× bigger": "2배 크게",
    "4× bigger": "4배 크게",
    "The script to say (joined text comes first)": "읽을 대본 (이어진 문구가 앞에 붙어요)",
    "The music: mood, instruments, tempo": "음악: 분위기, 악기, 빠르기",
    "The sound: what makes it, where": "소리: 무엇이, 어디서 내는 소리인지",
    "Join one video card and any voiceover, music and sound effect cards. The music goes quieter under the voice.": "영상 카드 하나와 보이스오버·음악·효과음 카드를 이으세요. 목소리가 나올 때 음악은 작아져요.",
    "Passed on": "넘기는 중",
    "Pass this one on": "이걸로 넘기기",
    "Remove these cards? What they made stays in the library.": "이 카드들을 지울까요? 만든 결과는 라이브러리에 남아요.",
    "This card takes one picture: join only one.": "이 카드는 사진 한 장만 받아요: 하나만 이으세요.",
    "This card takes one clip: join only one.": "이 카드는 클립 하나만 받아요: 하나만 이으세요.",
    "Loading…": "불러오는 중…",
    "No pictures made yet.": "아직 만든 사진이 없어요.",
    "Undo": "실행 취소",
    "Join one picture into this card.": "이 카드에 사진 한 장을 이으세요.",
    "Join the picture to change into this card.": "바꿀 사진을 이 카드에 이으세요.",
    "Join one video card into this card.": "이 카드에 영상 카드 하나를 이으세요.",
    "Join a voiceover, music or sound effect card into this card.": "이 카드에 보이스오버·음악·효과음 카드를 이으세요.",
    "Mixing is done on this computer: free.": "믹스는 이 컴퓨터에서 해요: 무료.",
    "Ad set": "광고 세트",
    "Make the ads": "광고 만들기",
    "Join the product photo, a generated scene, or both. Joined text is the headline when the card has none.": "제품 사진, 생성한 장면, 또는 둘 다 이으세요. 카드에 헤드라인이 없으면 이어진 문구가 헤드라인이 돼요.",
    "Some checks need a look.": "확인이 필요한 검사가 있어요.",
    "Review and arrange": "검토하고 배치 편집",
    "Join a picture into this card: a product photo, a generated scene, or both.": "이 카드에 사진을 이으세요: 제품 사진, 생성한 장면, 또는 둘 다.",
    "Talking person": "말하는 사람",
    "Join one photo of the person, and the words to say (a text card) or a voiceover card.": "인물 사진 한 장과, 말할 문구(문구 카드)나 보이스오버 카드를 이으세요.",
    "What they say (joined text comes first)": "할 말 (이어진 문구가 앞에 붙어요)",
    "Use only a photo of someone who agreed to it, and say the video is AI-made where it is shown.": "동의한 사람의 사진만 쓰고, 영상을 내보낼 때 AI로 만들었다고 표시하세요.",
    "Join one photo of the person into this card.": "이 카드에 인물 사진 한 장을 이으세요.",
    " + an unpublished price": " + 공개되지 않은 가격",
    "price not published": "가격 미공개",
    "Presenter video": "발표자 영상",
    "the script's length, 9:16 + 1:1 + 16:9": "대본 길이, 9:16 + 1:1 + 16:9",
    "Photo of the person (face clear, looking at the camera)": "인물 사진 (얼굴이 또렷하고 카메라를 보는)",
    "What they say": "할 말",
    "Captions (SRT file)": "자막 (SRT 파일)",
    "Language versions (optional): the script in each language": "언어 버전 (선택): 언어별 대본",
    "The person says the script": "인물이 대본을 말하기",
    "Master (with sound)": "마스터 (소리 포함)",
    "The person must be a photo.": "인물은 사진이어야 해요.",
    "Write what the person says, or join a voiceover.": "인물이 할 말을 쓰거나 보이스오버를 이으세요.",
    "The script can be at most 5,000 characters.": "대본은 최대 5,000자예요.",
    "Setting up the person took more than 10 minutes.": "인물 설정이 10분 넘게 걸렸어요.",
    "Photo of the person": "인물 사진",
    "The clip comes back landscape with the person re-framed to the centre and the background redrawn: things beside them, like a map or a product, do not stay.": "영상은 가로로 나오고, 인물이 가운데로 다시 잡히며 배경은 새로 그려져요: 옆에 있던 지도나 제품은 남지 않아요.",
    "A person in one photo says your script to camera, with captions, optional music and versions in other languages, the same person in each. The person is re-framed to the centre and the background redrawn, so use a photo of the person alone.": "사진 한 장 속 인물이 카메라를 보고 대본을 말해요. 자막, 선택 음악, 다른 언어 버전까지 같은 사람으로 만들어요. 인물은 가운데로 다시 잡히고 배경은 새로 그려지니, 인물만 있는 사진을 쓰세요.",
    "Pieces": "요소별",
    "Drag the logo, the words or the button on their own.": "로고, 문구, 버튼을 하나씩 끌어 옮기세요.",
    // timeline
    "Timeline": "타임라인",
    "Put clips in order and trim them, add music, voice lines and captions, then make the video in one shape. Made on this computer: free.": "클립을 순서대로 놓고 자르고, 음악·내레이션·자막을 넣은 뒤 한 비율로 영상을 만들어요. 이 컴퓨터에서 만들어서 무료예요.",
    "New edit": "새 편집",
    "Edit name": "편집 이름",
    "Between clips": "클립 사이",
    "Short fade": "짧은 페이드",
    "Long fade": "긴 페이드",
    "Keep the clips' own sound": "클립 원래 소리 살리기",
    "Delete edit": "편집 삭제",
    "Add clips from the library on the right.": "오른쪽 라이브러리에서 클립을 추가하세요.",
    "Play": "재생",
    "Pause": "일시정지",
    "The preview plays the cuts and captions; music and voices are heard in the made video.": "미리보기는 컷과 자막만 재생해요. 음악과 목소리는 만든 영상에서 들려요.",
    "Videos": "영상",
    "Sounds": "소리",
    "Add a file": "파일 추가",
    "A video for the video track, or a sound": "영상 트랙용 영상이나 소리",
    "Click a clip, sound or caption to change it. Drag clips to reorder them.": "클립·소리·자막을 클릭해 바꾸세요. 클립은 끌어서 순서를 바꿔요.",
    "Add a caption at the playhead": "재생 위치에 자막 추가",
    "Captions from a script": "대본으로 자막 만들기",
    "Make the video · free": "영상 만들기 · 무료",
    "My first edit": "첫 편집",
    "Clip": "클립",
    "Starts at (s)": "시작 (초)",
    "Ends at (s)": "끝 (초)",
    "Trim to the playhead": "재생 위치까지 자르기",
    "Split at the playhead": "재생 위치에서 나누기",
    "Volume": "볼륨",
    "The music goes quieter under the voice.": "목소리가 나올 때 음악이 작아져요.",
    "Move to the playhead": "재생 위치로 옮기기",
    "Caption": "자막",
    "No videos made yet.": "아직 만든 영상이 없어요.",
    "No sounds made yet.": "아직 만든 소리가 없어요.",
    "Put the playhead inside this clip first.": "먼저 재생 위치를 이 클립 안에 두세요.",
    "New caption": "새 자막",
    "Paste the script: each sentence becomes a caption, spread over the video.": "대본을 붙여 넣으세요: 문장마다 자막이 되어 영상 길이에 나눠져요.",
    "Name of the new edit": "새 편집 이름",
    "Untitled edit": "제목 없는 편집",
    "Delete this edit? Videos made from it stay in the library.": "이 편집을 지울까요? 만든 영상은 라이브러리에 남아요.",
    "Making the video…": "영상 만드는 중…",
    "Download the video": "영상 내려받기",
    "It is in the library too.": "라이브러리에도 있어요.",
    "Put at least one clip on the timeline.": "타임라인에 클립을 하나 이상 놓으세요.",
    "This edit was changed in another window. Reload it to see the latest.": "다른 창에서 이 편집이 바뀌었어요. 새로고침해서 최신 상태를 보세요.",
    "A clip on the timeline isn't a finished video.": "타임라인의 클립 중 완성되지 않은 영상이 있어요.",
    "Only videos go on the video track.": "영상 트랙에는 영상만 놓을 수 있어요.",
    "Captions couldn't be drawn on this computer; the SRT file has them.": "이 컴퓨터에서 자막을 입히지 못했어요. SRT 파일에는 들어 있어요.",
    // statuses that come from the server
    'queued': '대기 중', 'running': '진행 중', 'succeeded': '완료', 'failed': '실패', 'cancelled': '취소됨',
  };
  // the parts of a YouTube cut's summary, joined with "; "
  const ytNotes = t => t.split('; ').map(x => {
    let m;
    if ((m = x.match(/^(\d+) silence\(s\) of ([\d.]+) s or longer$/))) return `${m[2]}초 이상 무음 ${m[1]}곳`;
    if ((m = x.match(/^no silences of ([\d.]+) s or longer$/))) return `${m[1]}초 이상 무음 없음`;
    if ((m = x.match(/^(\d+) filler word\(s\)$/))) return `추임새 ${m[1]}개`;
    if (x === 'no filler words') return '추임새 없음';
    if (x === "filler words not found: speech recognition isn't installed") return '추임새는 못 찾았어요: 음성 인식이 설치돼 있지 않아요';
    return x;
  }).join('; ');
  const PATTERNS = [
    [/^Clip (\d+) is trimmed to nothing\.$/, (m, a) => `${a}번 클립이 잘려서 남은 게 없어요.`],
    [/^Clip (\d+) ends at ([\d.]+) s, earlier than its trim\.$/, (m, a, b) => `${a}번 클립은 ${b}초에 끝나서, 지정한 끝보다 짧아요.`],
    [/^(.+): edit of (\d+) clip\(s\)$/, (m, a, b) => `${a}: 클립 ${b}개 편집`],
    [/^Two pieces overlap \((.+)\): move them apart\.$/, (m, a) => `요소가 서로 겹쳐요 (${a.replace(/button/g, '버튼').replace(/text/g, '문구').replace(/logo/g, '로고').replace(/ and /g, '·')}): 떨어뜨려 주세요.`],
    [/^(Scene (\d+)|Brand colour) · Hook (\d+) · (.+)$/, (m, a, sn, h, fmt) => `${sn ? `장면 ${sn}` : '브랜드 색'} · 헤드라인 ${h} · ${KO[fmt] || fmt}`],
    [/^Deliver (.+): ((?:9:16|1:1|16:9|4:5)(?:, (?:9:16|1:1|16:9|4:5))*)$/, (m, a, b) => `${KO[a] || a} 납품: ${b}`],
    [/^(Presenter video|Launch film|Social cut) (9:16|1:1|16:9|4:5)$/, (m, a, b) => `${KO[a] || a} ${b}`],
    [/^(\w+) captions \(SRT\)$/, (m, a) => `${KO[a] || a} 자막 (SRT)`],
    [/^(\w+) version$/, (m, a) => KO[a] ? `${KO[a]} 버전` : null],
    [/^Runway couldn't use this photo as a person: (.+)$/, (m, a) => `Runway가 이 사진을 인물로 쓰지 못했어요: ${a}`],
    [/^Run this card for about \$([\d.]+)\?$/, (m, a) => `이 카드를 실행할까요? 약 $${a}가 들어요.`],
    [/^Run this card for about (\d+) credits\?$/, (m, a) => `이 카드를 실행할까요? 약 ${a}크레딧이 들어요.`],
    [/^Make a (\d+) s clip for about (\d+) credits\?$/, (m, a, b) => `${a}초 클립을 만들까요? 약 ${b}크레딧이 들어요.`],
    [/^Still generating: (.+)\. Run this card when it has finished\.$/, (m, a) => `아직 생성 중: ${a.split(', ').map(x => KO[x] || x).join(', ')}. 끝나면 이 카드를 실행하세요.`],
    [/^Nothing made yet in: (.+)\. Run that card first\.$/, (m, a) => `아직 만든 결과가 없어요: ${a.split(', ').map(x => KO[x] || x).join(', ')}. 그 카드를 먼저 실행하세요.`],
    [/^Words and button cover (\d+)% of the picture\.( Over 20% tends to reach fewer people: shorten it\.)?$/, (m, a, b) => `문구와 버튼이 화면의 ${a}%를 차지해요.` + (b ? ' 20%가 넘으면 도달이 줄어드는 경향이 있어요: 줄이세요.' : '')],
    [/^Text contrast ([\d.]+):1 against the background\.( Below 4\.5:1 is hard to read; use a calmer photo\.)?$/, (m, a, b) => `배경 대비 글자 명암비 ${a}:1.` + (b ? ' 4.5:1보다 낮으면 읽기 어려워요. 더 차분한 사진을 쓰세요.' : '')],
    [/^Smallest text is about (\d+) px on a phone\.( Too small: shorten the line under the headline\.)?$/, (m, a, b) => `가장 작은 글자가 휴대폰에서 약 ${a}px이에요.` + (b ? ' 너무 작아요: 헤드라인 아래 문구를 줄이세요.' : '')],
    [/^Other templates \((\d+)\)$/, (m, a) => `다른 템플릿 (${a})`],
    [/^Earlier clips \((\d+)\)$/, (m, a) => `이전 클립 ${a}개`],
    [/^(\d+) cr$/, (m, a) => `${a}크레딧`],
    [/^· (.+) · (\d+) s$/, (m, a, b) => `· ${a} · ${b}초`],
    [/^(\d+) shots$/, (m, a) => `샷 ${a}개`],
    [/^Music (\d+) s$/, (m, a) => `음악 ${a}초`],
    [/^(\d+) dub\(s\)$/, (m, a) => `더빙 ${a}개`],
    [/^(\d+) images$/, (m, a) => `이미지 ${a}장`],
    [/^(\d+) scenes$/, (m, a) => `장면 ${a}개`],
    [/^(\d+) stills \(video later, after you approve them\)$/, (m, a) => `스틸 ${a}장 (영상은 승인한 뒤에)`],
    [/^([A-Z]{2}) voice$/, (m, a) => `${a} 목소리`],
    [/^Up to (\d+)\. Mark people as "Person" so their face stays the same\.$/, (m, a) => `최대 ${a}장. 사람은 "인물"로 표시해야 얼굴이 유지돼요.`],
    [/^Up to (\d+)\. Refer to them in order: the first image, the second image…$/, (m, a) => `최대 ${a}장. 순서대로 부르세요: 첫 번째 이미지, 두 번째 이미지…`],
    [/^(.+): about (\d+) credits per image\.$/, (m, a, b) => `${a}: 이미지당 약 ${b}크레딧`],
    [/^Music: it sounds muffled: almost nothing above 2 kHz \((-?\d+) dB; a crisp ad track is about -18 dB\)\.$/, (m, a) => `음악: 먹먹해요. 2kHz 이상이 거의 없어요 (${a}dB, 선명한 광고 음악은 약 -18dB).`],
    [/^Music: it goes nearly silent from ([\d.]+) s, inside the film\.$/, (m, a) => `음악: 영상 도중 ${a}초부터 거의 무음이에요.`],
    [/^Music: it is very uneven: long quiet stretches and a few loud hits\.$/, () => '음악: 음량이 고르지 않아요. 조용한 구간이 길고 몇 번만 크게 쳐요.'],
    [/^Music: it is ([\d.]+) s long, shorter than the film \(([\d.]+) s\)\.$/, (m, a, b) => `음악: ${a}초로 영상(${b}초)보다 짧아요.`],
    [/^Cuts moved onto the music's beat \((\d+) BPM\): the shots are ([\d.]+) s shorter in all\.$/, (m, a, b) => `컷을 음악 비트(${a} BPM)에 맞췄어요. 전체가 ${b}초 짧아졌어요.`],
    [/^Steps \((\d+)\)$/, (m, a) => `단계 ${a}개 · 자세히`],
    [/^Show all (\d+)$/, (m, a) => `모두 보기 (${a})`],
    [/^(\d+) keyframe\(s\): stills first, motion only after you approve them$/, (m, a) => `키프레임 ${a}장: 스틸 먼저, 승인한 것만 영상으로`],
    [/^(.*) \(not set up\)$/, (m, a) => `${a} (설정 안 됨)`],
    [/^(\d+(?:\.\d+)?) s$/, (m, a) => `${a}초`],
    [/^(\d[\d,]*) characters$/, (m, a) => `${a}자`],
    [/^· (\d[\d,]*) characters · about (\d[\d,.]*) credits$/, (m, a, b) => `· ${a}자 · 약 ${b}크레딧`],
    [/^(\d[\d,.]*) credits$/, (m, a) => `${a}크레딧`],
    [/^about (\d[\d,.]*) credits$/, (m, a) => `약 ${a}크레딧`],
    [/^(\d+) (Main image|Benefits|Inside view|Lifestyle|How to use|Size)$/, (m, a, b) => `${a} ${KO[b]}`],
    [/^(.*) · (\d+) images · drag to change the upload order$/, (m, a, b) => `${a} · 이미지 ${b}장 · 끌어서 올릴 순서 바꾸기`],
    [/^Still needed: (.*)$/, (m, a) => `아직 필요: ${a.split(' · ').map(x => ko(x) ?? x).join(' · ')}`],
    [/^(Make video|Remake video) · ~(\d+) cr$/, (m, a, b) => `${KO[a]} · 약 ${b}크레딧`],
    [/^(16:9|1:1) video · ([\d.]+) s$/, (m, a, b) => `${a} 영상 · ${b}초`],
    [/^Whole set: (\d+) to check$/, (m, a) => `세트 전체: 확인 ${a}개`],
    [/^About (\d+) credits\. Only the painted part \((.*)\) changes; the rest stays as it is\. You can undo it for free\.$/,
      (m, a, b) => `약 ${a}크레딧. 칠한 부분(${b.split(' ').map(w => ({ top: '위', bottom: '아래', middle: '가운데', centre: '가운데', left: '왼쪽', right: '오른쪽' })[w] || w).join(' ')})만 바뀌고 나머지는 그대로예요. 무료로 되돌릴 수 있어요.`],
    [/^(\d+) photos? · (\d+) facts?$/, (m, a, b) => `사진 ${a}장 · 사실 ${b}개`],
    [/^From the product card "(.*)": its close-ups and facts go along automatically, unless you add a photo here\.$/, (m, a) => `제품 카드 "${a}"의 클로즈업과 사실이 자동으로 함께 들어가요. 여기에 사진을 올리면 그 사진을 대신 써요.`],
    [/^New pictures ×(\d) · ~(\d+) cr$/, (m, a, b) => `새 사진 ${a}장 · 약 ${b}크레딧`],
    [/^Pick from (\d) new$/, (m, a) => `새 사진 ${a}장 중 고르기`],
    [/^Pick step (\d)$/, (m, a) => `${a}단계 사진 고르기`],
    [/^Real: (.*)$/, (m, a) => `실물: ${a}`],
    [/^Make (\d) new pictures for about (\d+) credits\?$/, (m, a, b) => `새 사진 ${a}장을 만들까요? 약 ${b}크레딧이 들어요.`],
    [/^(\d) of (\d) new pictures failed; pick from the rest\.$/, (m, a, b) => `새 사진 ${b}장 중 ${a}장이 실패했어요. 나머지에서 고르세요.`],
    [/^Learned from: (.*)$/, (m, a) => `계기: ${a}`],
    [/^Check: (.*)$/, (m, a) => `검사: ${a}`],
    [/^Prompts say: (.*)$/, (m, a) => `프롬프트 문구: ${a}`],
    [/^Check · ~\$([\d.]+)$/, (m, a) => `검사 · 약 $${a}`],
    [/^Compare the whole set \((\d+) differ\)$/, (m, a) => `세트 전체 비교 (${a}장 다름)`],
    [/^Start · ~(\d+) cr$/, (m, a) => `시작 · 약 ${a}크레딧`],
    [/^Which part has this colour\? \((#[0-9a-f]{6}), (.*)\)$/, (m, a, b) => `이 색은 어느 부위인가요? (${a}, ${b})`],
    [/^Said as: (.*)$/, (m, a) => `실제 발음: ${a}`],
    [/^Cropping to this shape would keep only (\d+)% of the picture and look soft; the whole picture is shown on a blurred fill\.$/, (m, a) => `이 비율로 자르면 화면의 ${a}%만 남아 흐릿해져요. 흐린 배경 위에 전체 화면을 보여줘요.`],
    [/^The frame follows the product \((\d+)% of the picture kept\); the whole product stays in view\.$/, (m, a) => `화면이 제품을 따라가요(원본의 ${a}% 사용). 제품은 항상 전부 보여요.`],
    [/^Checked (\d+) older clip\(s\)$/, (m, a) => `이전 클립 ${a}개 검사함`],
    [/^Use (.*)$/, (m, a) => `${KO[a] || a}로 바꾸기`],
    [/^The brand font has no (\w+) letters; captions use (.*)\.$/, (m, a, b) => `브랜드 폰트에 ${KO[a] || a} 글자가 없어서 자막은 ${b} 폰트를 써요.`],
    [/^No font with (\w+) letters on this computer: captions would show empty boxes, so only the SRT file is made\.$/, (m, a) => `이 컴퓨터에 ${KO[a] || a} 글자가 있는 폰트가 없어요. 자막이 빈 네모로 나오므로 SRT 파일만 만들어요.`],
    [/^Translate the script into (.*) with Claude for about \$0\.02\?$/, (m, a) => `대본을 ${a.split(', ').map(x => KO[x] || x).join(', ')}로 번역할까요? Claude 사용료 약 $0.02가 들어요.`],
    [/^(\w+): (About .*)$/, (m, a, b) => KO[a] ? `${KO[a]}: ${b}` : m],
    [/^About ([\d.]+) s to say; fits the (\d+) s film at a natural pace\.$/, (m, a, b) => `읽는 데 약 ${a}초: ${b}초 영상에 자연스러운 속도로 들어가요.`],
    [/^About ([\d.]+) s to say for ([\d.]+) s of room: read at ([\d.]+)x speed to fit, or trim a little\.$/, (m, a, b, c) => `읽는 데 약 ${a}초, 여유는 ${b}초: ${c}배속으로 읽거나 조금 줄이세요.`],
    [/^About ([\d.]+) s to say but only ([\d.]+) s of room: cut about (\d+) (words|syllables), or make the film longer\. Faster than 1\.15x sounds rushed\.$/, (m, a, b, c, d) => `읽는 데 약 ${a}초인데 여유는 ${b}초뿐이에요: ${d === 'words' ? '단어' : '음절'} 약 ${c}개를 줄이거나 영상을 늘리세요. 1.15배보다 빠르면 급하게 들려요.`],
    [/^~(\d+) cr for the (.*); mixing, level and captions are free\.$/, (m, a, b) => `${b.replace('sound effects', '효과음').replace('voice', '목소리').replace('music', '음악').replace(/ and /g, ', ').replace(/^sound$/, '사운드')}에 약 ${a}크레딧, 믹싱·음량·자막은 무료예요.`],
    [/^Sound level (-?[\d.]+) LUFS \(target -14\), peak (-?[\d.]+) dBTP\.$/, (m, a, b) => `음량 ${a} LUFS (목표 -14), 피크 ${b} dBTP.`],
    [/^Sound level came out at (-?[\d.]+) LUFS, peak (-?[\d.]+) dBTP: louder than the target, so platforms will turn it down\.$/, (m, a, b) => `음량이 ${a} LUFS, 피크 ${b} dBTP로 목표보다 커요: 플랫폼이 소리를 줄여서 재생해요.`],
    [/^Sound level came out at (-?[\d.]+) LUFS \(target -14\): its peaks are already near the top, so it plays a little quieter than most videos\. YouTube and most apps turn loud videos down but never turn quiet ones up\.$/, (m, a) => `음량이 ${a} LUFS예요 (목표 -14): 피크가 이미 상한에 가까워서 다른 영상보다 조금 작게 들려요. 유튜브와 대부분의 앱은 큰 영상은 줄이지만 작은 영상을 키우지는 않아요.`],
    [/^Captions burned in \((\d+) lines\), kept above the bottom bar; SRT file too\.$/, (m, a) => `자막 ${a}줄을 입혔어요 (하단 바 위). SRT 파일도 있어요.`],
    [/^The voice ends ([\d.]+) s before the film does\.$/, (m, a) => `내레이션이 영상보다 ${a}초 먼저 끝나요.`],
    [/^The voice runs ([\d.]+) s past the end of the film and is cut off: shorten the script\.$/, (m, a) => `내레이션이 영상보다 ${a}초 길어서 잘려요. 대본을 줄이세요.`],
    [/^Make the voice( and music)? for about (\d+) credits, then mix, level and caption the film\?$/, (m, a, b) => `목소리${a ? '와 음악' : ''}을 만들고(약 ${b}크레딧) 믹싱·음량·자막까지 할까요?`],
    [/^(\d+) of (\d+) stills approved · (\d+) clip\(s\) picked$/, (m, a, b, c) => `이미지 ${b}개 중 ${a}개 승인 · 클립 ${c}개 선택`],
    [/^Shot ([\d, ]+) · (\d+) s each · ~(\d+) cr$/, (m, a, b, c) => `${a}번 샷 · 각 ${b}초 · 약 ${c}크레딧`],
    [/^Shot (\d+)$/, (m, a) => `샷 ${a}`],
    [/^Scene (\d+)$/, (m, a) => `장면 ${a}`],
    [/^Sound mix: (.+)$/, (m, a) => `사운드 믹스: ${a.split(', ').map(x => ({voice: '목소리', music: '음악', sfx: '효과음', effects: '효과음', original: '원래 소리'})[x] || x).join(', ')}`],
    [/^Edit of (\d+) clips?$/, (m, a) => `클립 ${a}개 편집`],
    [/^Dub to (.+)$/, (m, a) => `${KO[a] || a} 더빙`],
    [/^(\d+) line\(s\) corrected; the SRT and the clips are made again\.(?: Learned: (.+))?$/, (m, a, b) => `${a}줄을 고쳤어요. SRT와 클립을 다시 만들었어요.` + (b ? ` 배운 단어: ${b}` : '')],
    [/^Uploading (\d+) of (\d+)…$/, (m, a, b) => `${b}개 중 ${a}번째 올리는 중…`],
    [/^(\d+) videos: each made with these settings, one after another$/, (m, a) => `영상 ${a}개: 같은 설정으로 하나씩 차례로 만들어요`],
    [/^(Your clip|Best moment (\d+) \(([\d:]+)–([\d:]+)\)) · (Shorts, TikTok, Reels 9:16|Instagram feed 4:5|Reels cover)$/, (m, a, n, b, c, kind) =>
      `${n ? `하이라이트 ${n} (${b}–${c})` : '내 클립'} · ${({'Shorts, TikTok, Reels 9:16': '쇼츠·틱톡·릴스 9:16', 'Instagram feed 4:5': '인스타그램 피드 4:5', 'Reels cover': '릴스 커버'})[kind]}`],
    [/^((?:#\S+ ?)+) — edit before posting\.$/, (m, a) => `${a.trim()} — 올리기 전에 다듬어 주세요.`],
    [/^Best moment (\d+) \(([\d:]+)–([\d:]+)\)$/, (m, a, b, c) => `하이라이트 ${a} (${b}–${c})`],
    [/^The video is too short to pick (\d+) s moments from\.$/, (m, a) => `영상이 짧아서 ${a}초짜리 순간을 고를 수 없어요.`],
    [/^([\d:]+): ((?:lively voice|a lot said|a question or exclamation|the strongest stretch left)(?:, (?:lively voice|a lot said|a question or exclamation|the strongest stretch left))*)( · “.*”)?$/,
      (m, a, b, c) => `${a}: ${b.split(', ').map(x => ({'lively voice': '목소리에 힘이 있음', 'a lot said': '말이 많음', 'a question or exclamation': '질문·감탄', 'the strongest stretch left': '남은 구간 중 가장 좋음'})[x]).join(', ')}${c || ''}`],
    [/^(\d+) words\.$/, (m, a) => `단어 ${a}개.`],
    [/^([\d.]+) s cut \((.+)\): ([\d:]+) → ([\d:]+)\.( Every other stretch is framed closer, so the jump cuts read as edits\.)?$/, (m, a, b, c, d, z) => `${a}초를 잘랐어요 (${ytNotes(b)}): ${c} → ${d}.` + (z ? ' 컷마다 번갈아 확대해서 점프컷이 편집처럼 보여요.' : '')],
    [/^Nothing to cut: (.+)\.$/, (m, a) => `자를 곳이 없어요: ${ytNotes(a)}.`],
    [/^Thumbnail (\d+) \(frame at ([\d:]+)\)$/, (m, a, b) => `썸네일 ${a} (${b} 장면)`],
    [/^([\d.]+) s of silence cut in (\d+) place\(s\): ([\d:]+) → ([\d:]+)\.$/, (m, a, b, c, d) => `무음 ${a}초를 ${b}곳에서 잘랐어요: ${c} → ${d}.`],
    [/^No silences of ([\d.]+) s or longer\.$/, (m, a) => `${a}초 이상의 무음이 없어요.`],
    [/^(\d+) captions\.$/, (m, a) => `자막 ${a}개.`],
    [/^(\d+) frames picked for sharpness, light and colour(?:, titled "(.+)")?\.$/, (m, a, b) => `선명도·밝기·색감으로 ${a}장을 골랐어요` + (b ? `, 제목 "${b}".` : '.')],
    [/^(\d+) s from ([\d:]+) of the original\.$/, (m, a, b) => `원본 ${b}부터 ${a}초.`],
    [/^Not levelled: (.*)$/, (m, a) => `음량을 맞추지 못했어요: ${a}`],
    [/^(.+?, .+)$/, m => { const p = m.split(', '); return p.every(x => KO[x]) ? p.map(x => KO[x]).join(', ') : null; }],   // a list of known names
    [/^Make (\d+) new pictures for about (\d+) credits\?$/, (m, a, b) => `새 이미지 ${a}장을 만들까요? 약 ${b}크레딧이 들어요.`],
    [/^Make (\d+) pictures for about (\d+) credits\?$/, (m, a, b) => `이미지 ${a}장을 만들까요? 약 ${b}크레딧이 들어요.`],
    [/^Check the whole set with Claude for about \$([\d.]+)\?$/, (m, a) => `Claude로 세트 전체를 검사할까요? 약 $${a}가 들어요.`],
    [/^Which part has this colour\? \((.+)\)$/, (m, a) => `이 색은 어느 부분인가요? (${a})`],
    [/^Make another clip of shot (\d+) for about (\d+) credits\?$/, (m, a, b) => `${a}번 샷 클립을 하나 더 만들까요? 약 ${b}크레딧이 들어요.`],
    [/^Make the voice( and music)? for about (\d+) credits, then mix, level and caption the film\?$/, (m, a, b) => `${a ? '목소리와 음악' : '목소리'}을 만들고(약 ${b}크레딧) 믹싱·음량·자막까지 마무리할까요?`],
    [/^Translate the script into (.+) with Claude for about \$0\.02\?$/, (m, a) => `Claude로 대본을 ${a.split(', ').map(x => KO[x] || x).join(', ')}(으)로 번역할까요? 약 $0.02가 들어요.`],
    [/^Remove this brand kit\? (.+)$/, (m, a) => `이 브랜드 키트를 지울까요? ${a}`],
    [/^Shot (\d+) → (.+) \(~(\d+) cr\)$/, (m, a, b, c) => `${a}번 샷 → ${b} (약 ${c}크레딧)`],
    [/^(.+?) or (.+)$/, (m, a, b) => (KO[a] && KO[b]) ? `${KO[a]} 또는 ${KO[b]}` : null],   // a form's "any one of" group
    [/^(Review the keyframes: .+?shots\.) Shot ([\d, ]+) came back as a copy of the first still: make another still for it\.$/, (m, a, b) => `${KO[a]} ${b}번 샷은 첫 스틸을 그대로 베낀 이미지예요: 그 샷의 스틸을 하나 더 만드세요.`],
    [/^(.+?) · est\. \$([\d.]+)( · take (\d+))?$/, (m, a, b, c, d) => `${KO[a] || a} · 예상 $${b}` + (d ? ` · 테이크 ${d}` : '')],
    [/^Take (\d+)(?:\/(\d+))?$/, (m, a, b) => `테이크 ${a}` + (b ? `/${b}` : '')],
    [/^(.+) · (Queued|Generating|Done|Failed|Cancelled)$/, (m, a, b) => `${ko(a) ?? a} · ${KO[b]}`],   // a library card: kind · status
    [/^Make another clip of shot (\d+) for about (\d+) credits\?$/, (m, a, b) => `${a}번 샷 클립을 하나 더 만들까요? 약 ${b}크레딧이 들어요.`],
    [/^Animate shot ([\d, ]+) \((\d) clip\(s\) each\) for about (\d+) credits\?$/, (m, a, b, c) => `${a}번 샷을 샷당 ${b}개씩 영상으로 만들까요? 약 ${c}크레딧이 들어요.`],
    [/^(\d+) stills \(video later, after you approve them\)$/, (m, a) => `스틸 ${a}장 (영상은 승인 후 따로)`],
    [/^Leaves out: (.*)$/, (m, a) => `제외: ${a}`],
    [/^(Headline|Picture|Format): "(.*)" wins on (click-through rate|conversion rate \(per click\)) \(([\d.]+%) vs ([\d.]+%) for the rest, ([\d,]+) impressions, (\d+)% sure\)\.$/,
      (m, d, w, met, a, b, n, p) => `${{Headline: '헤드라인', Picture: '사진', Format: '형식'}[d]}: "${w}"이(가) ${met.startsWith('click') ? '클릭률' : '전환율'}에서 이겼어요 (${a}, 나머지 평균 ${b}, 노출 ${n}, 확신도 ${p}%).`],
    [/^(Headline|Picture|Format): too early to call; about ([\d,]+) more impressions on the smallest option\.$/, (m, d, n) => `${{Headline: '헤드라인', Picture: '사진', Format: '형식'}[d]}: 아직 판단하기 일러요. 가장 적은 쪽에 노출이 약 ${n}회 더 필요해요.`],
    [/^(Headline|Picture|Format): no clear winner yet \((.*) leads, (\d+)% sure\)\.$/, (m, d, w, p) => `${{Headline: '헤드라인', Picture: '사진', Format: '형식'}[d]}: 아직 확실한 승자가 없어요 (${w} 앞섬, 확신도 ${p}%).`],
    [/^(\d+) ad\(s\) matched from (\d+) row\(s\) · compared on (.*) · ([\d,]+) impressions(.*)$/, (m, a, b, met, n, rest) => `${b}행 중 광고 ${a}개 매칭 · 비교 기준 ${met.startsWith('click') ? '클릭률' : '전환율'} · 노출 ${n}` + rest.replace(/ · (\d+) row\(s\) not from this batch/, ' · 이 배치가 아닌 행 $1개')],
    [/^Chosen because (.+)\.$/, (m, a) => '고른 이유: ' + a.replace('a person or hand acts in this shot, the hardest thing for video models', '사람이나 손이 동작하는 샷(영상 모델이 가장 약한 부분)')
      .replace(/the camera moves \((.+?)\)/, (x, c) => `카메라가 움직임(${{'push in': '밀고 들어가기', 'pull back': '뒤로 빠지기', orbit: '돌아가기', 'tilt / crane': '틸트·크레인', 'slide / track': '옆으로 이동', handheld: '핸드헬드', macro: '매크로', 'top-down': '위에서 내려다보기'}[c] || c})`)
      .replace('it needs sound made with the picture', '화면과 함께 소리가 필요함').replace('it is 1080p', '1080p 화질') + '.'],
    [/^(.+): about (\d+)% chance of a motion problem \((.+)\), (\d+) credits\.$/, (m, a, n, src, c) => `${a}: 움직임 문제 확률 약 ${n}% (${src.replace(/^(\d+) of the studio's own clips$/, '우리 스튜디오 클립 $1개 기준').replace(/^a starting estimate and (\d+) of the studio's clips$/, '초기 추정치 + 우리 클립 $1개').replace('a starting estimate', '초기 추정치')}), ${c}크레딧.`],
    [/^(.+) costs (\d+) but has about (\d+)%\.$/, (m, a, b, c) => `${a}는 ${b}크레딧으로 더 싸지만 문제 확률이 약 ${c}%예요.`],
    [/^It makes (\d+) s instead of (\d+) s\.$/, (m, a, b) => `${b}초 대신 ${a}초로 만들어요.`],
    [/^It always adds sound \(it can be turned down in finishing\)\.$/, () => '항상 소리가 함께 만들어져요(마무리 단계에서 줄일 수 있어요).'],
    [/^Shot (\d+) · (.+) · ~(\d+) cr(?: · \+ (.+))?$/, (m, a, b, c, d) => `샷 ${a} · ${b} · 약 ${c}크레딧` + (d ? ` · ${d}로도 비교` : '')],
    [/^~(\d+) credits$/, (m, a) => `약 ${a}크레딧`],
    [/^\+ 1 take on (.+)$/, (m, a) => `+ ${a}로 1개`],
    [/^No video model that is set up can make this shot( with sound)?( in 1080p)?\.$/, (m, a, b) => `설정된 영상 모델 중 이 샷을${a ? ' 소리와 함께' : ''}${b ? ' 1080p로' : ''} 만들 수 있는 게 없어요.`],
    [/^The shots are nearly all the same distance \((.+)\)\. The same picture repeated reads as a slideshow, not a film\.$/, (m, a) => `샷이 거의 다 같은 거리예요 (${a.replace(/Macro detail/g, '매크로 디테일').replace(/Close-up/g, '클로즈업').replace(/Medium/g, '미디엄').replace(/Wide/g, '와이드').replace(/Hero/g, '히어로')}). 같은 그림이 반복되면 영상이 아니라 슬라이드쇼처럼 보여요.`],
    [/^Shots (\d+) and (\d+) are the same size with the same camera move: the cut between them will look like a jump\.$/, (m, a, b) => `${a}번과 ${b}번 샷이 크기도 카메라 움직임도 같아요. 둘 사이 컷이 튀어 보여요.`],
    [/^The product takes only (\d+)% of the frame in shot (\d+) \((.+) shots need about (\d+)% or more\); the rest is background\.$/, (m, a, b, c, d) => `${b}번 샷에서 제품이 화면의 ${a}%밖에 안 돼요 (${{medium: '미디엄', 'close-up': '클로즈업', hero: '히어로', 'macro detail': '매크로 디테일'}[c] || c} 샷은 ${d}% 이상 필요). 나머지는 배경이에요.`],
    [/^The product runs into the edge of the frame in shot (\d+): it looks cut off\.$/, (m, a) => `${a}번 샷에서 제품이 화면 가장자리에 닿아 잘려 보여요.`],
    [/^A person appears only in shot (\d+); one shot with a hand among product-only shots looks like a different film\.$/, (m, a) => `${a}번 샷에만 사람이 나와요. 제품만 나오는 샷들 사이에 손 나오는 샷 하나는 다른 영상처럼 보여요.`],
    [/^(fast cutting|steady cutting|slow, lingering shots), (\d+) shots, ([\d.]+) s on average$/, (m, a, n, s) => `${{'fast cutting': '빠른 컷', 'steady cutting': '일정한 컷', 'slow, lingering shots': '느리고 여운 있는 샷'}[a]}, ${n}샷, 평균 ${s}초`],
    [/^(bright, airy|dark, moody|balanced exposure), (high contrast|soft, low contrast|moderate contrast), (vivid colour|muted palette|natural colour), (warm light|cool light|neutral white balance)$/, (m, a, b, c, d) => [{'bright, airy': '밝고 산뜻함', 'dark, moody': '어둡고 분위기 있음', 'balanced exposure': '적당한 밝기'}[a], {'high contrast': '높은 대비', 'soft, low contrast': '부드러운 낮은 대비', 'moderate contrast': '보통 대비'}[b], {'vivid colour': '선명한 색', 'muted palette': '차분한 색감', 'natural colour': '자연스러운 색'}[c], {'warm light': '따뜻한 빛', 'cool light': '차가운 빛', 'neutral white balance': '중립적인 색온도'}[d]].join(', ')],
    [/^A hand is on or over the product from ([\d.]+) to ([\d.]+) s\. This check can't tell whether the action is physically right \(a held object sticking to the fingers or floating, hands appearing or vanishing, hardware moving the wrong way\): watch this part yourself\.$/, (m, a, b) => `${a}~${b}초에 손이 제품 위에 있어요. 이 검사는 동작이 물리적으로 맞는지(물건이 손가락에 붙거나 떠 있음, 손이 갑자기 생기거나 사라짐, 부품이 잘못 움직임)는 판단하지 못해요. 이 부분은 직접 보세요.`],
    [/^Sudden jump at ([\d.]+) s: a cut or a glitch, not smooth motion\.$/, (m, a) => `${a}초에 갑자기 튀어요: 부드러운 움직임이 아니라 컷이나 오류예요.`],
    [/^Brightness flickers at ([\d.]+) s\.$/, (m, a) => `${a}초에 밝기가 깜빡여요.`],
    [/^The product changes shape or detail at ([\d.]+) s\. Look closely before using it\.$/, (m, a) => `${a}초에 제품 모양이나 디테일이 바뀌어요. 쓰기 전에 자세히 보세요.`],
    [/^By ([\d.]+) s the product looks quite different from the start\. A camera move can do this; check the shape and hardware\.$/, (m, a) => `${a}초쯤 제품이 처음과 꽤 달라 보여요. 카메라 무빙 때문일 수 있으니 모양과 부품을 확인하세요.`],
    [/^The product reaches the edge of the frame at ([\d.]+) s\.$/, (m, a) => `${a}초에 제품이 화면 가장자리에 닿아요.`],
    [/^([\d.]+) s$/, (m, a) => `${a}초`],
    [/^(With the maker|Art director review|Client review|Approved)((?: · changed since approval)?)((?: · \d+ open comment\(s\))?)$/, (m, a, b, c) => KO[a] + (b ? ' · 승인 후 변경됨' : '') + c.replace(/ · (\d+) open comment\(s\)/, ' · 미해결 코멘트 $1개')],
    [/^Changed since the client approved it \((\d+) picture\(s\)\): it needs approval again\.$/, (m, a) => `클라이언트 승인 후 사진 ${a}장이 바뀌었어요. 다시 승인받아야 해요.`],
    [/^It is at "(.*)": that step isn't possible now\.$/, (m, a) => `지금은 "${KO[a] || a}" 단계라 그 작업을 할 수 없어요.`],
    [/^(\d+) ad version\(s\) came back as a stretched copy of the original and won't be offered\.$/, (m, a) => `광고용 ${a}장이 원본을 늘린 복사본이라 제외했어요.`],
    [/^Scene ([\d, ]+): the product fills too much of the photo to fill the frame without cutting it or covering it with words, so the whole photo is shown above the words\. For full-frame ads use a wider or taller shot with calm space above or below the product\.$/, (m, a) => `장면 ${a}: 제품이 사진을 너무 많이 차지해서, 꽉 채우면 제품이 잘리거나 글자에 가려요. 그래서 사진 전체를 글자 위에 보여줘요. 꽉 찬 광고에는 제품 위아래로 여백이 있는 넓거나 세로로 긴 사진을 쓰세요.`],
    [/^Scene ([\d, ]+): product not marked, so the whole photo is shown above the words\. Mark the product on a scene to let its photo fill the frame\.$/, (m, a) => `장면 ${a}: 제품 위치가 표시되지 않아 사진 전체를 글자 위에 보여줘요. 장면에 제품 위치를 표시하면 사진이 화면을 채워요.`],
    [/^(\d+) ready · (\d+) held back(.*)$/, (m, a, b, c) => `${a}개 준비 · ${b}개 보류` + c.replace(/ · (\d+) scene\(s\) left out/, ' · 장면 $1개 제외')],
    [/^(\d+) ads, laid out and checked \(local\)$/, (m, a) => `광고 ${a}개 레이아웃·검사 (로컬)`],
    [/^Copy of (the picture in use|the person reference): not counted$/, (m, a) => `${a === 'the picture in use' ? '지금 쓰는 사진' : '기준 인물 사진'}의 복사본: 집계 제외`],
    [/^Not enough credits \((\d+) left\)$/, (m, a) => `크레딧 부족 (${a} 남음)`],
    [/^This needs about (\d+) credits but the Runway account has (\d+)\. Add credits first; nothing was sent\.$/, (m, a, b) => `약 ${a}크레딧이 필요한데 Runway 계정에 ${b}크레딧만 있어요. 먼저 충전하세요. 아무것도 보내지 않았어요.`],
    [/^Make (\d+) pictures for about (\d+) credits\?$/, (m, a, b) => `사진 ${a}장을 만들까요? 약 ${b}크레딧이 들어요.`],
    [/^(\d+) of (\d+) judged$/, (m, a, b) => `${b}장 중 ${a}장 판정`],
    [/^(Check the set|Check again) · ~\$([\d.]+)$/, (m, a, b) => `${KO[a]} · 약 $${b}`],
    [/^Check the whole set with Claude for about \$([\d.]+)\?$/, (m, a) => `Claude로 세트 전체를 점검할까요? 약 $${a}가 들어요.`],
    [/^(Scene|Step \d) doesn't match the rest of the set: (.*)$/, (m, a, b) => `${a.replace(/^Step (\d)$/, '$1단계').replace('Scene', '장면')}이(가) 세트의 다른 사진과 달라요: ${b}`],
    [/^· version ([AB])$/, (m, a) => `· ${a} 버전`],
    [/^(Feed square 1:1|Feed portrait 4:5|Story \/ Reels 9:16)( · version [AB])? · arranged by hand$/, (m, a, b) => `${KO[a]}${b ? ` · ${b.slice(-1)} 버전` : ''} · 직접 편집함`],
    [/^(Feed square 1:1|Feed portrait 4:5|Story \/ Reels 9:16) · version ([AB])$/, (m, a, b) => `${KO[a]} · ${b} 버전`],
    [/^(Feed square 1:1|Feed portrait 4:5|Story \/ Reels 9:16) · version B$/, (m, a) => `${KO[a]} · B 버전`],
    [/^Reel 9:16 · ([\d.]+) s$/, (m, a) => `릴스 9:16 · ${a}초`],
    [/^Feature (\d) photo \(optional: (the product on your brand colour|the header photo|the product)\)$/, (m, a) => `특징 ${a} 사진 (선택: 없으면 제품)`],
    [/^Feature (\d) title \(max 160\)$/, (m, a) => `특징 ${a} 제목 (최대 160자)`],
    [/^Feature (\d) text \(max 1000\)$/, (m, a) => `특징 ${a} 설명 (최대 1000자)`],
    [/^A\+ (header 970x600|feature (\d) \(300x300\)|highlights image \(300x300\))$/, (m, a, b) => b ? `A+ 특징 ${b} (300x300)` : a.startsWith('header') ? 'A+ 헤더 970x600' : 'A+ 하이라이트 이미지 (300x300)'],
    [/^Fix · ~(\d+) cr$/, (m, a) => `수정 · 약 ${a}크레딧`],
    [/^Generated step (\d)$/, (m, a) => `생성된 ${a}단계`],
    [/^Adds: (.*)$/s, (m, a) => `추가되는 문장: ${a}`],
    [/^From the brand kit: (.*)$/, (m, a) => `브랜드 키트 설정: ${a}`],
    [/^about \$(\d[\d.]*)$/, (m, a) => `약 $${a}`],
    [/^(\d+) succeeded$/, (m, a) => `${a}개 완료`],
    [/^for (\d+) images? on (.*)$/, (m, a, b) => `${KO[b] || b}에서 이미지 ${a}장`],
    [/^· ([\d.]+) s on (.*?)(?: · (\d+) credits)?$/, (m, a, b, c) => `· ${KO[b] || b}에서 ${a}초` + (c ? ` · ${c}크레딧` : '')],
    [/^for a ([\d.]+) s test on (.*), then$/, (m, a, b) => `${KO[b] || b}에서 ${a}초 테스트, 이어서`],
    [/^for the full ([\d.]+) s\.$/, (m, a) => `전체 ${a}초`],
  ];
  const ATTRS = ['placeholder', 'title', 'aria-label'];
  const SKIP = 'script,style,textarea,.prompt,.g-text small,[data-no-i18n],#brandName';
  // every language but English is a dictionary plus patterns; another language is one more file that calls
  // studioLang.add() (static/i18n-es.js). Text the language doesn't have stays English, never blank.
  const LANGS = { en: { name: 'English' }, ko: { name: '한국어', dict: KO, patterns: PATTERNS } };
  const orig = new WeakMap();              // text node -> English
  const shown = new WeakMap();             // text node or element -> what this file last put there
  let lang = 'en';

  const translate = (L, en) => {
    if (!L || !L.dict) return null;
    const t = en.trim(); if (!t) return null;
    if (L.dict[t]) return en.replace(t, L.dict[t]);
    for (const [re, f] of L.patterns || []) { const m = t.match(re); if (!m) continue; const r = f(...m); if (r != null) return en.replace(t, r); }   // null: not this pattern after all
    return null;
  };
  const ko = en => translate(LANGS.ko, en);   // the Korean patterns call this for their parts
  const tr = en => translate(LANGS[lang], en);
  // A node's text is new English from the app unless it is exactly what this file last wrote there: comparing
  // with the current language's translation took Spanish left on screen for English when switching to Korean.
  function textNode(n) {
    const p = n.parentElement; if (!p || p.closest(SKIP)) return;
    let en = orig.get(n);
    if (en === undefined || (n.nodeValue !== en && n.nodeValue !== shown.get(n))) { en = n.nodeValue; orig.set(n, en); }   // new text from the app
    const chip = p.closest('.chip'); if (chip && !chip.dataset.en) chip.dataset.en = en.trim();
    if (p.tagName === 'OPTION' && !p.hasAttribute('value')) p.setAttribute('value', en.trim());
    const want = tr(en) ?? en;
    shown.set(n, want);
    if (n.nodeValue !== want) n.nodeValue = want;
  }
  function attrs(el) {
    if (el.closest(SKIP) && el.tagName !== 'TEXTAREA') return;
    let mine = shown.get(el); if (!mine) shown.set(el, (mine = {}));
    for (const a of ATTRS) {
      const key = 'i18n' + a.replace(/-./g, s => s[1].toUpperCase()).replace(/^./, c => c.toUpperCase());
      const cur = el.getAttribute(a); if (cur == null) continue;
      let en = el.dataset[key];
      if (en === undefined || (cur !== en && cur !== mine[a])) { en = cur; el.dataset[key] = en; }
      const want = tr(en) ?? en;
      mine[a] = want;
      if (cur !== want) el.setAttribute(a, want);
    }
  }
  function walk(root) {
    if (root.nodeType === 3) return textNode(root);
    if (root.nodeType !== 1) return;
    attrs(root);
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    let n; while ((n = w.nextNode())) n.nodeType === 3 ? textNode(n) : attrs(n);
  }
  // the switch shows one button per language this page has, so adding a language file adds its button
  function buttons() {
    for (const box of document.querySelectorAll('.langsw')) {
      const have = [...box.querySelectorAll('[data-lang-set]')].map(b => b.dataset.langSet).join();
      if (have === Object.keys(LANGS).join()) continue;
      box.textContent = ''; box.setAttribute('data-no-i18n', '');   // each name in its own language
      for (const [code, L] of Object.entries(LANGS)) {
        const b = document.createElement('button');
        b.type = 'button'; b.dataset.langSet = code; b.lang = code; b.textContent = L.name;
        box.append(b);
      }
      box.style.gridTemplateColumns = `repeat(${Object.keys(LANGS).length}, 1fr)`;
    }
  }
  function apply() {
    if (!document.body) return;
    document.documentElement.lang = lang;
    buttons();
    walk(document.body);
    for (const b of document.querySelectorAll('[data-lang-set]')) b.setAttribute('aria-pressed', b.dataset.langSet === lang);
  }
  // every popup goes through the same switch, line by line: the credit confirmations were English in the Korean page,
  // each one would have needed its own wrapper (2026-12-09)
  const lines = m => String(m).split('\n').map(l => tr(l) ?? l).join('\n');
  for (const name of ['confirm', 'prompt', 'alert']) {
    const native = window[name].bind(window);
    window[name] = (m, ...rest) => native(lang !== 'en' && m != null ? lines(m) : m, ...rest);
  }
  const pick = () => {
    let want = null;
    try { want = localStorage.getItem('studio-lang'); } catch {}
    if (want && LANGS[want]) return want;
    const nav = (navigator.language || '').slice(0, 2).toLowerCase();
    return want === null && LANGS[nav] ? nav : 'en';
  };
  window.studioLang = {
    get: () => lang,
    t: s => (tr(String(s)) ?? s),          // for text that never reaches the page (confirm boxes)
    set(l) { if (!LANGS[l]) return; lang = l; try { localStorage.setItem('studio-lang', l); } catch {} apply(); },
    names: () => Object.fromEntries(Object.entries(LANGS).map(([c, L]) => [c, L.name])),
    // another language: its English → translation dictionary and its own patterns
    add(code, L) { LANGS[code] = L; const was = lang; lang = pick(); if (lang !== was || lang === code) apply(); else buttons(); },
    missing: code => Object.keys(KO).filter(k => !(LANGS[code]?.dict || {})[k]),   // what a language still shows in English
  };
  lang = pick();
  let busy = false;
  new MutationObserver(list => {
    if (busy || lang === 'en') return;
    busy = true;
    for (const m of list) {
      if (m.type === 'characterData') textNode(m.target);
      else if (m.type === 'attributes') attrs(m.target);
      else m.addedNodes.forEach(walk);
    }
    busy = false;
  }).observe(document.documentElement, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS });
  document.addEventListener('click', e => { const b = e.target.closest('[data-lang-set]'); if (b) window.studioLang.set(b.dataset.langSet); });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', apply); else apply();
})();
