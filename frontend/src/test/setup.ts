import { configure } from '@testing-library/dom'
import { beforeEach } from 'vitest'
import { forgetOwn } from '../features/schedule/was'

/* Ожидание `findBy*`/`waitFor` — 3 с вместо 1: утверждения те же, а тяжёлые экраны в полном прогоне
   рисуются по 1–1,5 с — секундный предел красил их через раз. */
configure({ asyncUtilTimeout: 3000 })

beforeEach(forgetOwn)
