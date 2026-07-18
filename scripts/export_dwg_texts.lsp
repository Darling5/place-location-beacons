(vl-load-com)

(defun ibl:text-value (data / value item)
  (setq value "")
  (foreach item data
    (if (or (= (car item) 1) (= (car item) 3))
      (setq value (strcat value (cdr item)))
    )
  )
  value
)

(defun c:IBL_EXPORT_TEXTS (/ path file set index entity data point value tab)
  (setq path (getfiled "Export local CAD text landmarks" "cad-text-landmarks.tsv" "tsv" 1))
  (if path
    (progn
      (setq file (open path "w"))
      (setq tab (chr 9))
      (setq set (ssget "_X" '((0 . "TEXT,MTEXT,ATTRIB"))))
      (setq index 0)
      (while (and set (< index (sslength set)))
        (setq entity (ssname set index))
        (setq data (entget entity))
        (setq point (cdr (assoc 10 data)))
        (setq value (ibl:text-value data))
        (if (and point (> (strlen value) 0))
          (write-line
            (strcat "ENTITY" tab "1=" value tab "10="
                    (rtos (car point) 2 12) "," (rtos (cadr point) 2 12))
            file
          )
        )
        (setq index (1+ index))
      )
      (close file)
      (princ (strcat "\nExported local text landmarks: " (itoa index)))
    )
  )
  (princ)
)

(princ "\nRun IBL_EXPORT_TEXTS to export local registration landmarks.")
(princ)
