const accessHeaders = {Authorization: 'Bearer ' + (sessionStorage.getItem('access') || '')}
const accessForm = document.createElement('form')
accessForm.innerHTML = `
  <label>角色访问码 <input type="password" required autocomplete="off" placeholder="请输入管理员分配的访问码"></label>
  <button>使用访问码</button>
  <button type="button">退出</button>`
document.body.prepend(accessForm)
accessForm.onsubmit = event => {
  event.preventDefault()
  sessionStorage.setItem('access', accessForm.querySelector('input').value.trim())
  location.reload()
}
accessForm.querySelector('[type=button]').onclick = () => {
  sessionStorage.removeItem('access')
  location.reload()
}
window.addEventListener('pageshow', event => {
  if (event.persisted) location.reload()
})
