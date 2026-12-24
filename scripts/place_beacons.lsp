(defun ibl:ensure-layer (name color)
  (if (not (tblsearch "LAYER" name))
    (entmakex
      (list '(0 . "LAYER")
            '(100 . "AcDbSymbolTableRecord")
            '(100 . "AcDbLayerTableRecord")
            (cons 2 name)
            '(70 . 0)
            (cons 62 color)
            (cons 6 "Continuous"))))
  name
)

(defun ibl:delete-on-layer (layer / ss i)
  (setq ss (ssget "_X" (list (cons 8 layer) (cons 410 (getvar "CTAB")))))
  (if ss
    (progn
      (setq i 0)
      (repeat (sslength ss)
        (entdel (ssname ss i))
        (setq i (1+ i)))))
)

(defun ibl:has-layer-entities (layer)
  (not (null (ssget "_X" (list (cons 8 layer) (cons 410 (getvar "CTAB"))))))
)

(defun ibl:3d (point)
  (list (car point) (cadr point) 0.0)
)

(defun ibl:mm (value)
  (if (and (boundp '*ibl-cad-unit-mm*) (> *ibl-cad-unit-mm* 0.0))
    (/ value *ibl-cad-unit-mm*)
    value)
)

(defun ibl:save-copy (path)
  (cond
    ((or (null path) (= path ""))
      (princ "\nERROR: OUTPUT DWG PATH IS REQUIRED\n"))
    ((findfile path)
      (princ (strcat "\nERROR: OUTPUT FILE ALREADY EXISTS; CHOOSE A NEW PATH: " path "\n")))
    (T
      (command-s "_.SAVE" path)
      (if (findfile path)
        (princ (strcat "\nSAVED BEACON DRAWING COPY: " path "\n"))
        (princ (strcat "\nERROR: DRAWING COPY WAS NOT CREATED: " path "\n")))))
  (princ)
)

(defun ibl:add-beacon (point layer label radius text-height / p)
  (setq p (ibl:3d point))
  (entmakex (list '(0 . "CIRCLE") (cons 8 layer) (cons 10 p) (cons 40 radius)))
  (entmakex
    (list '(0 . "TEXT")
          (cons 8 layer)
          (cons 10 p)
          (cons 11 p)
          (cons 40 text-height)
          (cons 1 label)
          (cons 7 "Standard")
          '(50 . 0.0)
          '(72 . 1)
          '(73 . 2)))
)

(defun ibl:add-link (a b layer)
  (entmakex (list '(0 . "LINE") (cons 8 layer) (cons 10 (ibl:3d a)) (cons 11 (ibl:3d b))))
)

(defun ibl:add-stat-line (a b layer)
  (entmakex (list '(0 . "LINE") (cons 8 layer) (cons 10 (ibl:3d a)) (cons 11 (ibl:3d b))))
)

(defun ibl:add-stat-text (point value height layer color / data)
  (setq data
    (list '(0 . "TEXT")
          (cons 8 layer)
          (cons 10 (ibl:3d point))
          (cons 40 height)
          (cons 1 value)
          (cons 7 (getvar "TEXTSTYLE"))
          '(50 . 0.0)))
  (if color (setq data (append data (list (cons 62 color)))))
  (entmakex data)
)

(defun ibl:add-statistics (layer / minx maxy left right top bottom x y step)
  (setq minx (apply 'min (mapcar 'car *ibl-points*)))
  (setq maxy (apply 'max (mapcar 'cadr *ibl-points*)))
  (if (and (boundp '*ibl-allow-mixed*) *ibl-allow-mixed* (= *ibl-beacon-type* "BL"))
    (setq minx (+ minx (ibl:mm 520000.0))))
  (setq left minx
        right (+ minx (ibl:mm 500000.0))
        top (+ maxy (ibl:mm 145000.0))
        bottom (+ maxy (ibl:mm 45000.0))
        x (+ minx (ibl:mm 8000.0))
        y (- top (ibl:mm 12000.0))
        step (ibl:mm 9500.0))
  (ibl:add-stat-line (list left top) (list right top) layer)
  (ibl:add-stat-line (list right top) (list right bottom) layer)
  (ibl:add-stat-line (list right bottom) (list left bottom) layer)
  (ibl:add-stat-line (list left bottom) (list left top) layer)
  (ibl:add-stat-text (list x y) "定位信标部署信息总结" (ibl:mm 6500.0) layer 1)
  (setq y (- y step))
  (ibl:add-stat-text
    (list x y)
    (strcat "信标类型=" *ibl-beacon-type* "  部署颜色=" *ibl-colors* "  排除颜色=" *ibl-excluded-colors*)
    (ibl:mm 5000.0) layer nil)
  (setq y (- y step))
  (ibl:add-stat-text
    (list x y)
    (strcat "信标总数=" (itoa (length *ibl-points*))
            "  连线总数=" (itoa *ibl-link-count*)
            "  连续区域=" (itoa *ibl-region-count*))
    (ibl:mm 5500.0) layer 1)
  (setq y (- y step))
  (ibl:add-stat-text
    (list x y)
    (strcat "间距上限=" (rtos (/ *ibl-spacing* 1000.0) 2 1) "米"
            "  最大/中位间距=" (rtos (/ *ibl-max-link* 1000.0) 2 1) "/"
            (rtos (/ *ibl-median-link* 1000.0) 2 1) "米")
    (ibl:mm 5000.0) layer nil)
  (setq y (- y step))
  (ibl:add-stat-text
    (list x y)
    (strcat "单点连接数=" (itoa *ibl-degree-min*) "-" (itoa *ibl-degree-max*)
            "  闭合包边=" (itoa *ibl-closed-perimeter-count*) "/" (itoa *ibl-region-count*)
            "  参考依据=PDF风险色块区域")
    (ibl:mm 5000.0) layer nil)
  (setq y (- y step))
  (ibl:add-stat-text
    (list x y)
    (strcat "覆盖完整率=" (rtos *ibl-coverage-percent* 2 1) "%"
            "  最大覆盖间隙=" (rtos (/ *ibl-max-coverage-gap* 1000.0) 2 1) "米"
            "  斜向连线=" (itoa *ibl-diagonal-link-count*) "条"
            "  排除区信标/穿越连线=" (itoa *ibl-excluded-point-count*) "/" (itoa *ibl-excluded-link-count*))
    (ibl:mm 5000.0) layer 1)
  (setq y (- y step))
  (ibl:add-stat-text (list x y) (strcat "各区域点位数：" *ibl-region-summary-1*) (ibl:mm 5000.0) layer nil)
  (setq y (- y step))
  (ibl:add-stat-text (list x y) *ibl-region-summary-2* (ibl:mm 5000.0) layer nil)
)

(defun ibl:place-validated (/ beacon-layer link-layer stats-layer opposite-layer radius text-height edge)
  (if (= *ibl-beacon-type* "UWB")
    (setq beacon-layer "LOC_UWB_BEACON"
          opposite-layer "LOC_BL_BEACON"
          radius (ibl:mm 3500.0)
          text-height (ibl:mm 1400.0))
    (setq beacon-layer "LOC_BL_BEACON"
          opposite-layer "LOC_UWB_BEACON"
          radius (ibl:mm 1200.0)
          text-height (ibl:mm 700.0)))
  (setq link-layer (strcat "LOC_" *ibl-beacon-type* "_LINK"))
  (if (and (boundp '*ibl-allow-mixed*) *ibl-allow-mixed*)
    (setq stats-layer (strcat "LOC_" *ibl-beacon-type* "_STATS"))
    (setq stats-layer "LOC_BEACON_STATS"))

  (if (and (ibl:has-layer-entities opposite-layer)
           (not (and (boundp '*ibl-allow-mixed*) *ibl-allow-mixed*)))
    (progn
      (princ (strcat "\nERROR: OPPOSITE BEACON TYPE EXISTS. CONFIRM DISJOINT MIXED MODE BEFORE CONTINUING: " opposite-layer "\n"))
      nil)
    (progn
      (ibl:ensure-layer beacon-layer 4)
      (ibl:ensure-layer link-layer 3)
      (ibl:ensure-layer stats-layer 2)
      (ibl:delete-on-layer beacon-layer)
      (ibl:delete-on-layer link-layer)
      (ibl:delete-on-layer stats-layer)
      (foreach point *ibl-points*
        (ibl:add-beacon point beacon-layer *ibl-beacon-type* radius text-height))
      (foreach edge *ibl-edges*
        (ibl:add-link (nth (car edge) *ibl-points*) (nth (cadr edge) *ibl-points*) link-layer))
      (ibl:add-statistics stats-layer)
      (command "_.REGENALL")
      (princ (strcat "\nPLACED " (itoa (length *ibl-points*)) " " *ibl-beacon-type* " BEACONS\n"))
      T))
  (princ)
)

(defun ibl:place ()
  (if (and (boundp '*ibl-validated*) *ibl-validated*
           (boundp '*ibl-points*) *ibl-points* *ibl-edges*
           (= (length *ibl-edges*) *ibl-link-count*)
           (= *ibl-coverage-percent* 100.0)
           (> *ibl-region-count* 0)
           (= *ibl-region-count* *ibl-closed-perimeter-count*)
           (= *ibl-excluded-point-count* 0) (= *ibl-excluded-link-count* 0)
           (= (getvar "TILEMODE") 1))
    (progn (setq *ibl-validated* nil) (ibl:place-validated))
    (princ "\nERROR: NOT A VALIDATED MODEL-SPACE PLAN. NO ENTITIES REMOVED.\n"))
  (princ)
)
